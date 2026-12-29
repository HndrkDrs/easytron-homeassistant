"""Observe rooms and heat pump to recommend a flow temperature.

This only reads. The entities of the heat pump come from another integration and
are selected in the options.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from math import isfinite
from typing import Any, NamedTuple

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_OFF,
    STATE_ON,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    CONF_CURVE_SLOPE,
    CONF_EXCLUDED_ROOMS,
    CONF_FLOW_TARGET,
    CONF_FLOW_TEMPERATURE,
    CONF_HEATING,
    CONF_OUTDOOR,
    CONF_ROOM_SETPOINT,
    CONF_TOLERANCE,
    DEFAULT_TOLERANCE,
    DOMAIN,
    ROOMSTATUS_FAULT,
    TYPE_SENSOR,
    TYPE_THERMOSTAT,
)
from .coordinator import EasytronCoordinator, RoomState
from .flow_learner import Advice, FlowLearner, RoomSample, Sample, Settings
from .schedule import SECOND_DAY, parse_week, phase_at

STORAGE_VERSION = 1
SAVE_INTERVAL = timedelta(minutes=15)
MIN_INTERVAL = timedelta(minutes=1)


class WarmUp(NamedTuple):
    """When a room has to start warming up for its next day phase."""

    start: datetime
    room: str
    duration: timedelta


def flow_store(hass: HomeAssistant, entry: ConfigEntry) -> Store[dict[str, Any]]:
    """Return the file with everything learned."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.flow")


class FlowObserver:
    """Feeds the learner with every update of the base station."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: EasytronCoordinator,
        options: Mapping[str, Any],
    ) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.options = options
        self.learner = FlowLearner()
        self.advice = Advice()
        self.flow_target: float | None = None
        self._store = flow_store(hass, coordinator.config_entry)
        self._last_sample: datetime | None = None
        self._last_save = dt_util.utcnow()

    @property
    def excluded(self) -> list[str]:
        """Return the IDs of the rooms that shall not have an influence."""
        return self.options.get(CONF_EXCLUDED_ROOMS, [])

    async def async_load(self) -> None:
        """Continue with what was learned before."""
        if stored := await self._store.async_load():
            self.learner = FlowLearner.from_dict(stored)
            # Forget settings that are not selected any more.
            slope, setpoint = self.learner.settings
            self.learner.settings = Settings(
                slope if self.options.get(CONF_CURVE_SLOPE) else None,
                setpoint if self.options.get(CONF_ROOM_SETPOINT) else None,
            )

    async def async_save(self) -> None:
        """Store everything learned."""
        await self._store.async_save(self.learner.as_dict())

    @callback
    def async_update(self) -> None:
        """Take a sample. Changes by the user update the coordinator as well."""
        now = dt_util.now()
        if not self.coordinator.last_update_success or (
            self._last_sample and now - self._last_sample < MIN_INTERVAL
        ):
            return
        self._last_sample = now
        outdoor = self._number(CONF_OUTDOOR)
        self.flow_target = self._number(CONF_FLOW_TARGET)
        if outdoor is not None and self.flow_target is not None:
            self.learner.add(now, self._sample(outdoor, self.flow_target))
        self.advice = self.learner.advice(
            outdoor,
            self.flow_target,
            self.excluded,
            self.options.get(CONF_TOLERANCE, DEFAULT_TOLERANCE),
        )
        if now - self._last_save >= SAVE_INTERVAL:
            self._last_save = now
            self._store.async_delay_save(self.learner.as_dict, 1)

    def _sample(self, outdoor: float, flow_target: float) -> Sample:
        rooms = {
            str(room.id): RoomSample(temperature, room.desired_temperature)
            for room in self.coordinator.data.rooms.values()
            if room.desired_temperature is not None
            and self._can_be_judged(room)
            and (temperature := self._room_temperature(room)) is not None
        }
        return Sample(
            outdoor=outdoor,
            flow_target=flow_target,
            rooms=rooms,
            flow=self._number(CONF_FLOW_TEMPERATURE),
            heating=self._is_on(CONF_HEATING),
            settings=Settings(
                self._number(CONF_CURVE_SLOPE), self._number(CONF_ROOM_SETPOINT)
            ),
        )

    @staticmethod
    def _can_be_judged(room: RoomState) -> bool:
        """Leave out rooms that are off, cooled, faulty or have an open window."""
        return not (
            room.is_standby
            or room.window_open
            or room.cooling
            or room.roomstatus == ROOMSTATUS_FAULT
        )

    def _room_temperature(self, room: RoomState) -> float | None:
        """Return the temperature, more precise than the one of the room itself."""
        devices = [
            device
            for did in room.device_ids
            if (device := self.coordinator.data.devices.get(did))
        ]
        for device_type in (TYPE_SENSOR, TYPE_THERMOSTAT):
            group = [device for device in devices if device.type == device_type]
            if any(not d.is_online or d.current_temperature is None for d in group):
                # The mean would jump, and a thermostat without contact may be stuck.
                return None
            if group:
                return sum(d.current_temperature or 0 for d in group) / len(group)
        return room.actual_temperature

    def _number(self, key: str) -> float | None:
        """Read a selected entity. Temperatures are returned in °C."""
        if (state := self.hass.states.get(self.options.get(key, ""))) is None:
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        if not isfinite(value):
            return None
        if state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == (
            UnitOfTemperature.FAHRENHEIT
        ):
            return TemperatureConverter.convert(
                value, UnitOfTemperature.FAHRENHEIT, UnitOfTemperature.CELSIUS
            )
        return value

    def _is_on(self, key: str) -> bool | None:
        state = self.hass.states.get(self.options.get(key, ""))
        if state is None or state.state not in (STATE_ON, STATE_OFF):
            return None
        return state.state == STATE_ON

    # -- results -------------------------------------------------------------
    def room_name(self, room_id: str) -> str:
        """Return the name of a room."""
        room = self.coordinator.data.rooms.get(int(room_id))
        return room.name if room else room_id

    @property
    def next_warm_up(self) -> WarmUp | None:
        """Return which room has to start warming up first, once this is learned."""
        warm_ups = [
            warm_up
            for room in self.coordinator.data.rooms.values()
            if str(room.id) not in self.excluded
            and self._can_be_judged(room)
            and (warm_up := self._warm_up(room))
        ]
        return min(warm_ups, default=None)

    def _warm_up(self, room: RoomState) -> WarmUp | None:
        temperature = self._room_temperature(room)
        if temperature is None or (next_day := _next_day_phase(room)) is None:
            return None
        start, target = next_day
        duration = self.learner.warm_up_time(str(room.id), target - temperature)
        if duration is None:
            return None
        return WarmUp(start - duration, room.name, duration)


def _next_day_phase(room: RoomState) -> tuple[datetime, float] | None:
    """Return when the target rises to the day temperature the next time."""
    if (week := parse_week(room.schedule)) is None:
        return None
    now = dt_util.now()
    for days in range(8):
        date = now.date() + timedelta(days=days)
        for phase in week[date.weekday()]:
            start = datetime.combine(
                date, datetime.min.time(), tzinfo=now.tzinfo
            ).replace(hour=phase.start // 60, minute=phase.start % 60)
            before = start - timedelta(minutes=1)
            if start <= now or phase_at(
                week, before.weekday(), before.hour * 60 + before.minute
            ):
                continue
            target = room.desired_temp_day
            if phase.type == SECOND_DAY and room.desired_temp_day2 is not None:
                target = room.desired_temp_day2
            return (start, target) if target is not None else None
    return None
