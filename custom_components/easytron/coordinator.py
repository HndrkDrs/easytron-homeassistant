"""Data update coordinator for EASYTRON."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import EasytronApiError, EasytronAuthError, EasytronClient
from .const import (
    BATTERY_TYPES,
    CHANGE_TARGET,
    DOMAIN,
    MAX_AUTH_FAILURES,
    OFFLINE_THRESHOLD,
    ROOMSTATE_LAST,
    ROOMSTATE_STANDBY,
    ROOMSTATE_WINDOW_OPEN,
    ROOMSTATES_OFF,
    ROOMSTATUS_FAULT,
    ROOMSTATUS_OFFSETS,
    SILENT_THRESHOLD,
    SLOW_UPDATE_INTERVAL,
    STALE_UPDATES,
    UPDATE_INTERVAL,
    VERSION_UPDATE_INTERVAL,
)
from .schedule import SECOND_DAY, Week, format_week, parse_week, phase_at

if TYPE_CHECKING:
    from .flow_observer import FlowObserver

_LOGGER = logging.getLogger(__name__)

# The base station needs a moment until it shows a change (1.5 s were enough).
CHANGE_DELAY = 2
STANDBY_CHECKS = 5

type EasytronConfigEntry = ConfigEntry[EasytronCoordinator]


@dataclass
class DeviceState:
    """State of a single paired Z-Wave device (radiator, sensor, floor, repeater)."""

    id: str
    name: str
    room: str
    node_id: int | None
    type: str
    current_temperature: float | None
    target_temperature: float | None
    battery: int | None
    is_failed: bool
    last_response: datetime | None
    interview_done: bool
    instances: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    neighbours: list[int] = field(default_factory=list)
    last_radio_frame: float | None = None

    @property
    def is_online(self) -> bool:
        if self.is_failed:
            return False
        return (
            self.last_response is None
            or dt_util.utcnow() - self.last_response < OFFLINE_THRESHOLD
        )

    @property
    def is_silent(self) -> bool:
        """Whether someone should have a look at this battery powered device."""
        return (
            self.type in BATTERY_TYPES
            and self.last_response is not None
            and dt_util.utcnow() - self.last_response > SILENT_THRESHOLD
        )

    @property
    def calls_for_heat(self) -> bool | None:
        """Heat demand, or None if the base station does not report any."""
        flags = [
            source[key]
            for source in (self.raw, *self.instances)
            for key in ("heatingActive", "calling", "callForHeat")
            if source.get(key) is not None
        ]
        return any(flags) if flags else None


@dataclass
class RoomState:
    """State of a heating room."""

    id: int
    name: str
    min_temperature: float | None
    max_temperature: float | None
    # Name inside the base station, which stays the same if a room is renamed
    original_name: str | None = None
    desired_temperature: float | None = None
    desired_temp_day: float | None = None
    desired_temp_day2: float | None = None
    desired_temp_night: float | None = None
    actual_temperature: float | None = None
    is_comfort_mode: bool | None = None
    roomstatus: int | None = None
    window_open: bool | None = None
    cooling: bool = False
    schedule_temp_min: float | None = None
    schedule_temp_max: float | None = None
    schedule: list[Any] = field(default_factory=list)
    device_ids: list[str] = field(default_factory=list)

    @property
    def _status(self) -> tuple[int, int] | None:
        """Split roomstatus into (offset, state), or None if it is no state."""
        for offset in ROOMSTATUS_OFFSETS:
            state = (self.roomstatus or 0) - offset
            if 1 <= state <= ROOMSTATE_LAST:
                return offset, state
        return None

    @property
    def status_offset(self) -> int | None:
        """What the room is doing: heating, cooling or neither."""
        return self._status[0] if self._status else None

    @property
    def state(self) -> int | None:
        """Operating state without the heating / cooling part."""
        return self._status[1] if self._status else None

    @property
    def scheduled_temperature(self) -> float | None:
        """Target the schedule asks for right now, or None if unknown."""
        if (week := parse_week(self.schedule)) is None:
            return None
        now = dt_util.now()
        phase = phase_at(week, now.weekday(), now.hour * 60 + now.minute)
        if phase is None:
            return self.desired_temp_night
        if phase.type == SECOND_DAY and self.desired_temp_day2 is not None:
            return self.desired_temp_day2
        return self.desired_temp_day

    @property
    def _is_below_night(self) -> bool:
        """Standby lowers the target below the night temperature."""
        return (
            self.desired_temperature is not None
            and self.desired_temp_night is not None
            and self.desired_temperature < self.desired_temp_night
        )

    @property
    def in_standby_scene(self) -> bool:
        """Whether the standby scene holds this room (while it is active)."""
        return self.state == ROOMSTATE_STANDBY or (
            self.state is None and self._is_below_night
        )

    @property
    def is_standby(self) -> bool | None:
        """Standby state, or None if it cannot be told."""
        if self.roomstatus is None:
            return None
        if self.state is not None:
            return self.state in ROOMSTATES_OFF
        if self._is_below_night:
            return True
        # Fault (99) and unknown codes: only the target temperature can tell.
        if self.desired_temperature is None:
            return True if self.roomstatus == ROOMSTATUS_FAULT else None
        if (
            self.min_temperature is not None
            and self.desired_temperature > self.min_temperature
        ):
            return False
        return None


@dataclass
class SystemState:
    """State of the base station."""

    controller_state: Any = None
    home_id: Any = None
    firmware: str | None = None
    remote_address: str | None = None
    name: str | None = None
    errors: list[Any] = field(default_factory=list)
    reorganization_running: bool = False
    reorganization_start_time: datetime | None = None
    internet: bool | None = None
    on_maintenance: bool = False


@dataclass
class EasytronData:
    """Everything read in one update."""

    devices: dict[str, DeviceState] = field(default_factory=dict)
    rooms: dict[int, RoomState] = field(default_factory=dict)
    system: SystemState = field(default_factory=SystemState)
    mesh: dict[int, list[int]] = field(default_factory=dict)


class EasytronCoordinator(DataUpdateCoordinator[EasytronData]):
    """Coordinator that polls all EASYTRON endpoints."""

    config_entry: EasytronConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: EasytronConfigEntry,
        client: EasytronClient,
        hub_id: str,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self.hub_id = hub_id
        # Set once the base station is in the device registry
        self.hub_device_id: str | None = None
        # Only if this is switched on in the options
        self.flow_observer: FlowObserver | None = None
        # Updates in a row without a device or room, by device identifier
        self.missed_updates: dict[str, int] = {}
        self._auth_failures = 0
        self._last_read: dict[str, datetime] = {}
        self._version: dict[str, Any] = {}
        self._rooms: dict[int, RoomState] = {}
        self._schedules: dict[int, list[Any]] = {}
        self._neighbours: dict[int, list[int]] = {}
        self._radio_frames: dict[int, float] = {}
        self._standby_lock = asyncio.Lock()
        self._standby_changes: dict[int, bool] = {}
        self._standby_requested: set[int] = set()

    # ------------------------------------------------------------------
    # Writing
    # ------------------------------------------------------------------
    async def async_request(self, call: Awaitable[dict[str, Any]]) -> dict[str, Any]:
        """Send a request and raise a translated error unless it succeeded."""
        try:
            result = await call
        except EasytronAuthError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except EasytronApiError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="request_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        if not result.get("success"):
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="request_rejected",
                translation_placeholders={"message": result.get("message") or "-"},
            )
        return result

    async def async_set_room_temperature(
        self, room_id: int, temperature: float, change_mode: int = CHANGE_TARGET
    ) -> None:
        """Set a room's current target, day or night temperature."""
        await self.async_request(
            self.client.set_temperature(room_id, temperature, change_mode)
        )
        await asyncio.sleep(CHANGE_DELAY)
        await self._show_changed_rooms()

    async def async_read_room_schedule(self, room_id: int) -> Week | None:
        """Read the schedule now. It may have been changed in the app."""
        room = self.data.rooms[room_id]
        result = await self.async_request(
            self.client.get_switchingtimes(room_id, room.original_name or room.name)
        )
        stored = result.get("switchingtimes")
        if stored:
            self._schedules[room_id] = room.schedule = stored
        return parse_week(stored)

    async def async_set_room_schedule(self, room_id: int, week: Week) -> None:
        """Write a schedule and verify what the base station stored."""
        room = self.data.rooms[room_id]
        await self.async_request(
            self.client.set_switchingtimes(
                room_id, room.original_name or room.name, format_week(week)
            )
        )
        await asyncio.sleep(CHANGE_DELAY)
        stored = await self.async_read_room_schedule(room_id)
        await self._show_changed_rooms()
        if stored != week:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="schedule_differs",
                translation_placeholders={"room": room.name},
            )

    async def async_set_room_standby(self, room_id: int, standby: bool) -> None:
        """Switch a room off or on and leave the other rooms as they are.

        The scene can only be ended for all rooms at once. Rooms that shall
        stay off are therefore put back into standby right afterwards.
        """
        self._standby_changes[room_id] = standby
        async with self._standby_lock:
            # Requests that arrived while waiting are handled together.
            changes, self._standby_changes = self._standby_changes, {}
            if changes:
                await self._change_standby(changes)

    async def _change_standby(self, changes: dict[int, bool]) -> None:
        active = (await self.async_request(self.client.scene_status())).get("isStandby")
        await self._refresh_rooms()
        current: set[int] = set()
        if active:
            # A faulty room may not show its state: remember our own request.
            current = {
                rid
                for rid, room in self.data.rooms.items()
                if room.in_standby_scene
                or (room.state is None and rid in self._standby_requested)
            }
        wanted = {rid for rid in current if changes.get(rid, True)}
        wanted |= {rid for rid, standby in changes.items() if standby}
        if wanted == current:
            return
        try:
            if active:
                await self.async_request(self.client.set_standby([]))
            if wanted:
                await self.async_request(self.client.set_standby(sorted(wanted)))
            self._standby_requested = wanted
            await self._wait_for_standby(wanted)
        finally:
            await self._show_changed_rooms()

    async def _show_changed_rooms(self) -> None:
        """Update the entities right away instead of with the next poll."""
        self._merge_room_list(
            self.data.rooms, await self._optional(self.client.room_list())
        )
        self.async_update_listeners()

    async def _refresh_rooms(self) -> None:
        self._merge_room_list(
            self.data.rooms, await self.async_request(self.client.room_list())
        )

    async def _wait_for_standby(self, wanted: set[int]) -> None:
        """Verify all rooms; faulty rooms do not show their state reliably."""
        wrong: list[str] = []
        for _ in range(STANDBY_CHECKS):
            await asyncio.sleep(CHANGE_DELAY)
            await self._refresh_rooms()
            wrong = [
                room.name
                for rid, room in self.data.rooms.items()
                if room.state is not None and room.in_standby_scene != (rid in wanted)
            ]
            if not wrong:
                return
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="standby_differs",
            translation_placeholders={"rooms": ", ".join(wrong)},
        )

    # ------------------------------------------------------------------
    # Reading
    # ------------------------------------------------------------------
    @staticmethod
    def _merge_room_list(rooms: dict[int, RoomState], roomlist: dict[str, Any]) -> None:
        """Update rooms from room_list: groups[].rooms[], dicts with an "id"."""
        for group in roomlist.get("groups") or []:
            for rl in group.get("rooms") or []:
                rid = _as_int(rl.get("id"))
                if rid is None:
                    continue
                # Create room if not already in allmodules
                if rid not in rooms:
                    rooms[rid] = RoomState(
                        id=rid,
                        name=rl.get("name") or f"Room {rid}",
                        min_temperature=None,
                        max_temperature=None,
                    )
                room = rooms[rid]
                room.desired_temperature = _as_float(rl.get("desiredTemperature"))
                room.original_name = rl.get("originalName") or room.original_name
                room.desired_temp_day = _as_float(rl.get("desiredTempDay"))
                room.desired_temp_day2 = _as_float(rl.get("desiredTempDay2"))
                room.desired_temp_night = _as_float(rl.get("desiredTempNight"))
                room.actual_temperature = _as_float(rl.get("actualTemperature"))
                room.is_comfort_mode = rl.get("isComfortMode")
                room.roomstatus = _as_int(rl.get("roomstatus"))
                room.window_open = (
                    bool(rl.get("windowPosition"))
                    or room.state == ROOMSTATE_WINDOW_OPEN
                )
                room.schedule_temp_min = _as_float(rl.get("scheduleTempMin"))
                room.schedule_temp_max = _as_float(rl.get("scheduleTempMax"))
                room.cooling = bool(rl.get("cooling"))
                # The minimum follows the night temperature and standby.
                for key, field_name in (
                    ("minTemperature", "min_temperature"),
                    ("maxTemperature", "max_temperature"),
                ):
                    if (value := _as_float(rl.get(key))) is not None:
                        setattr(room, field_name, value)

    async def _async_update_data(self) -> EasytronData:
        """Read everything. Only the device list is required."""
        try:
            modules = await self.client.dbmodules()
        except EasytronAuthError as err:
            self._auth_failures += 1
            if self._auth_failures >= MAX_AUTH_FAILURES:
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN, translation_key="auth_failed"
                ) from err
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except EasytronApiError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="request_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        self._auth_failures = 0
        if not modules.get("modules"):
            # Happens while the base station starts up.
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="no_devices")

        data = EasytronData(devices=_parse_devices(modules))
        rooms_complete = await self._read_rooms(data)
        await self._read_schedules(data)
        await self._read_system(data, modules)
        await self._read_mesh(data)
        if rooms_complete:
            self._remove_stale_devices(data)
        self._update_silent_devices_issue(data)
        return data

    async def _optional(self, call: Awaitable[dict[str, Any]]) -> dict[str, Any]:
        """Read something the integration can do without for a while."""
        try:
            result = await call
        except (EasytronApiError, EasytronAuthError) as err:
            _LOGGER.debug("Skipping optional data: %s", err)
            return {}
        return {} if result.get("success") is False else result

    def _is_due(self, key: str, interval: timedelta) -> bool:
        now = dt_util.utcnow()
        if (last := self._last_read.get(key)) and now - last < interval:
            return False
        self._last_read[key] = now
        return True

    async def _read_rooms(self, data: EasytronData) -> bool:
        """Read the rooms and return whether the list is complete."""
        # Fails while the heatapp service is starting: keep the known rooms then.
        allmodules = await self._optional(self.client.allmodules())
        rooms_raw = (allmodules.get("modules") or {}).get("rooms") or {}
        if rooms_raw:
            self._rooms = {
                rid: RoomState(
                    id=rid,
                    name=raw.get("name") or f"Room {rid}",
                    min_temperature=_as_float(raw.get("minTemperature")),
                    max_temperature=_as_float(raw.get("maxTemperature")),
                    device_ids=list(raw.get("modules") or {}),
                )
                for key, raw in rooms_raw.items()
                if (rid := _as_int(key)) is not None
            }
        data.rooms = self._rooms
        room_list = await self._optional(self.client.room_list())
        self._merge_room_list(data.rooms, room_list)
        for room in data.rooms.values():
            for did in room.device_ids:
                if (device := data.devices.get(did)) and not device.room:
                    device.room = room.name
        return bool(rooms_raw and room_list.get("groups"))

    async def _read_schedules(self, data: EasytronData) -> None:
        if self._is_due("schedules", SLOW_UPDATE_INTERVAL):
            for rid, room in data.rooms.items():
                result = await self._optional(
                    self.client.get_switchingtimes(rid, room.original_name or room.name)
                )
                if result.get("switchingtimes"):
                    self._schedules[rid] = result["switchingtimes"]
        for rid, room in data.rooms.items():
            room.schedule = self._schedules.get(rid, [])

    async def _read_system(self, data: EasytronData, modules: dict[str, Any]) -> None:
        if self._is_due("version", VERSION_UPDATE_INTERVAL):
            self._version = await self._optional(self.client.version()) or self._version
        ping = await self._optional(self.client.ping())
        info = await self._optional(self.client.systeminformation_get())
        clock = await self._optional(self.client.datetime_get())
        state = await self._optional(self.client.systemstate())
        reorganization = modules.get("reorganization") or {}
        data.system = SystemState(
            controller_state=modules.get("controllerState"),
            home_id=self._version.get("zway_homeid"),
            firmware=self._version.get("server") or self._version.get("heatcom"),
            remote_address=ping.get("remoteAddress"),
            name=info.get("name"),
            errors=state.get("errors") or [],
            reorganization_running=bool(reorganization.get("running")),
            reorganization_start_time=_as_datetime(reorganization.get("startTime")),
            internet=clock.get("internet"),
            on_maintenance=bool(modules.get("onMaintenance")),
        )

    async def _read_mesh(self, data: EasytronData) -> None:
        """Read the Z-Wave mesh from Z-Way (port 8083, best effort)."""
        nodes = [d.node_id for d in data.devices.values() if d.node_id]
        if self._is_due("mesh", SLOW_UPDATE_INTERVAL):
            neighbours = await asyncio.gather(
                *(self.client.zway_neighbours(node) for node in nodes)
            )
            frames = await asyncio.gather(
                *(self.client.zway_last_received(node) for node in nodes)
            )
            self._neighbours = dict(zip(nodes, neighbours, strict=True))
            self._radio_frames = {
                node: frame
                for node, frame in zip(nodes, frames, strict=True)
                if frame is not None
            }
        data.mesh = {n: self._neighbours[n] for n in nodes if n in self._neighbours}
        for device in data.devices.values():
            if device.node_id:
                device.neighbours = data.mesh.get(device.node_id, [])
                device.last_radio_frame = self._radio_frames.get(device.node_id)

    # ------------------------------------------------------------------
    # Upkeep
    # ------------------------------------------------------------------
    def device_identifier(self, device_id: str) -> str:
        """Device registry identifier of a Z-Wave device."""
        return f"{self.hub_id}_{device_id}"

    def room_identifier(self, room_id: int) -> str:
        """Device registry identifier of a room."""
        return f"{self.hub_id}_room_{room_id}"

    def current_identifiers(self, data: EasytronData) -> set[str]:
        """Identifiers of everything the base station knows."""
        return {
            self.hub_id,
            *(self.device_identifier(did) for did in data.devices),
            *(self.room_identifier(rid) for rid in data.rooms),
        }

    @callback
    def _remove_stale_devices(self, data: EasytronData) -> None:
        """Remove devices and rooms that were deleted from the base station."""
        registry = dr.async_get(self.hass)
        registered = {
            identifier: device.id
            for device in dr.async_entries_for_config_entry(
                registry, self.config_entry.entry_id
            )
            for domain, identifier in device.identifiers
            if domain == DOMAIN
        }
        current = self.current_identifiers(data)
        for identifier in {*registered, *self.missed_updates, *current}:
            if identifier in current:
                self.missed_updates[identifier] = 0
                continue
            missed = self.missed_updates.get(identifier, 0) + 1
            self.missed_updates[identifier] = missed
            if missed >= STALE_UPDATES and identifier in registered:
                _LOGGER.info("Removing %s, it is gone from the station", identifier)
                registry.async_remove_device(registered[identifier])

    @property
    def silent_devices_issue_id(self) -> str:
        """ID of the repair issue about devices without contact."""
        return f"silent_devices_{self.config_entry.entry_id}"

    @callback
    def _update_silent_devices_issue(self, data: EasytronData) -> None:
        """Ask the user to look after devices that lost contact."""
        silent = sorted(
            (d for d in data.devices.values() if d.is_silent and d.last_response),
            key=lambda d: (d.room, d.name),
        )
        if not silent:
            ir.async_delete_issue(self.hass, DOMAIN, self.silent_devices_issue_id)
            return
        lines = [
            f"- {d.name} ({d.room or '-'}): "
            f"{dt_util.as_local(d.last_response):%Y-%m-%d %H:%M}"
            for d in silent
            if d.last_response
        ]
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self.silent_devices_issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="silent_devices",
            translation_placeholders={
                "count": str(len(silent)),
                "devices": "\n".join(lines),
            },
        )


def _parse_devices(modules: dict[str, Any]) -> dict[str, DeviceState]:
    return {
        did: DeviceState(
            id=did,
            name=raw.get("name") or did,
            room=raw.get("room") or "",
            node_id=_as_int(raw.get("nodeid")),
            type=raw.get("type") or "unknown",
            current_temperature=_as_float(raw.get("currentTemperature")),
            target_temperature=_as_float(raw.get("desiredTemperature")),
            battery=_as_int(raw.get("battery")),
            is_failed=bool(raw.get("isFailed")),
            last_response=_as_datetime(raw.get("lastResponse")),
            interview_done=bool(raw.get("interviewDone")),
            instances=list(raw.get("instances") or []),
            raw=raw,
        )
        for did, raw in modules["modules"].items()
    }


def _as_int(v: Any) -> int | None:
    try:
        return int(v) if v is not None else None
    except TypeError, ValueError:
        return None


def _as_datetime(v: Any) -> datetime | None:
    """Convert a timestamp; the base station reports milliseconds."""
    ts = _as_int(v)
    if not ts or ts < 0:
        return None
    try:
        return dt_util.utc_from_timestamp(ts / 1000 if ts > 100_000_000_000 else ts)
    except OSError, ValueError, OverflowError:
        return None


def _as_float(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except TypeError, ValueError:
        return None
