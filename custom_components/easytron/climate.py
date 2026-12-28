"""Climate platform for EASYTRON — one entity per heating room.

The base station controls rooms, not single thermostats: all radiator
thermostats of a room share one target temperature.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    DOMAIN as CLIMATE_DOMAIN,
    PRESET_COMFORT,
    PRESET_SLEEP,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    DOMAIN,
    ROOMSTATES_MANUAL,
    ROOMSTATES_SCHEDULE,
    ROOMSTATUS_COOLING_OFFSET,
    ROOMSTATUS_HEATING_OFFSET,
    TYPE_SENSOR,
    TYPE_THERMOSTAT,
)
from .coordinator import DeviceState, EasytronConfigEntry
from .entity import EasytronRoomEntity, async_add_devices_and_rooms
from .schedule import WEEKDAYS, Phase, week_to_dict

# The coordinator combines requests for several rooms itself.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EasytronConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up a climate entity for every room."""
    async_add_devices_and_rooms(
        entry,
        async_add_entities,
        for_room=lambda room: [
            EasytronRoomClimate(entry.runtime_data, room, CLIMATE_DOMAIN)
        ],
    )


class EasytronRoomClimate(EasytronRoomEntity, ClimateEntity):
    """AUTO follows the room's schedule, HEAT is a manually set target."""

    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 0.5
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_hvac_modes = [HVACMode.AUTO, HVACMode.HEAT, HVACMode.OFF]
    _attr_preset_modes = [PRESET_COMFORT, PRESET_SLEEP]
    _attr_name = None  # use room device name

    def _devices(self, device_type: str) -> list[DeviceState]:
        devices = self.coordinator.data.devices
        return [
            devices[did]
            for did in self.room.device_ids
            if did in devices and devices[did].type == device_type
        ]

    @property
    def current_temperature(self) -> float | None:
        """Return the measured temperature of the room."""
        if self.room.actual_temperature is not None:
            return self.room.actual_temperature
        for device_type in (TYPE_SENSOR, TYPE_THERMOSTAT):
            values = [
                d.current_temperature
                for d in self._devices(device_type)
                if d.current_temperature is not None
            ]
            if values:
                return round(sum(values) / len(values), 1)
        return None

    @property
    def target_temperature(self) -> float | None:
        """Return the current target."""
        return self.room.desired_temperature

    @property
    def min_temp(self) -> float:
        """Return the lowest possible target."""
        value = self.room.min_temperature
        return 5.0 if value is None else value

    @property
    def max_temp(self) -> float:
        """Return the highest possible target."""
        value = self.room.max_temperature
        return 30.0 if value is None else value

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Return whether the room is off, follows the schedule or a manual target."""
        room = self.room
        if room.is_standby:
            return HVACMode.OFF
        if room.state in ROOMSTATES_SCHEDULE:
            return HVACMode.AUTO
        if room.state in ROOMSTATES_MANUAL:
            return HVACMode.HEAT
        # Fault or unknown code: compare with what the schedule asks for.
        scheduled = room.scheduled_temperature
        if room.desired_temperature is None or scheduled is None:
            return None
        if room.desired_temperature == scheduled:
            return HVACMode.AUTO
        return HVACMode.HEAT

    @property
    def hvac_action(self) -> HVACAction | None:
        """Only known if the base station reports it; never guessed."""
        room = self.room
        if room.is_standby:
            return HVACAction.OFF
        if room.status_offset == ROOMSTATUS_HEATING_OFFSET:
            return HVACAction.HEATING
        if room.status_offset == ROOMSTATUS_COOLING_OFFSET:
            return HVACAction.COOLING
        flags = [d.calls_for_heat for d in self._devices(TYPE_THERMOSTAT)]
        if True in flags:
            return HVACAction.HEATING
        return HVACAction.IDLE if False in flags else None

    @property
    def preset_mode(self) -> str | None:
        """Return whether the target is the day or night temperature."""
        room = self.room
        if room.desired_temperature is None:
            return None
        # isComfortMode stays false during normal day operation: compare targets.
        if room.is_comfort_mode or room.desired_temperature == room.desired_temp_day:
            return PRESET_COMFORT
        if room.desired_temperature == room.desired_temp_night:
            return PRESET_SLEEP
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return details that have no entity of their own."""
        room = self.room
        thermostats = self._devices(TYPE_THERMOSTAT)
        return {
            "day_temperature": room.desired_temp_day,
            "night_temperature": room.desired_temp_night,
            "window_open": room.window_open,
            "cooling": room.cooling,
            "roomstatus": room.roomstatus,
            # Thermostats fetch a new target when they wake up (every 5 minutes).
            "waiting_for_thermostats": [
                d.name
                for d in thermostats
                if d.target_temperature != room.desired_temperature
            ],
            "offline_thermostats": [d.name for d in thermostats if not d.is_online],
        }

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the current target temperature for this room."""
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is not None:
            await self._async_leave_standby()
            await self.coordinator.async_set_room_temperature(
                self._room_id, float(temp)
            )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Use the room's day or night temperature as the current target."""
        room = self.room
        temp = (
            room.desired_temp_day
            if preset_mode == PRESET_COMFORT
            else room.desired_temp_night
        )
        if temp is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="unknown_temperature"
            )
        await self._async_leave_standby()
        await self.coordinator.async_set_room_temperature(self._room_id, temp)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Switch off, or return to the schedule.

        Manual operation starts by setting a target.
        """
        if hvac_mode == self.hvac_mode:
            return
        if hvac_mode == HVACMode.OFF:
            await self.coordinator.async_set_room_standby(self._room_id, True)
            return
        if hvac_mode != HVACMode.AUTO:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="manual_needs_target"
            )
        await self._async_leave_standby()
        if self.hvac_mode == HVACMode.AUTO:
            return
        scheduled = self.room.scheduled_temperature
        if scheduled is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="unknown_schedule"
            )
        # The base station resumes the schedule when the target matches it.
        await self.coordinator.async_set_room_temperature(self._room_id, scheduled)

    async def async_turn_on(self) -> None:
        """End standby; the base station decides how the room continues."""
        await self._async_leave_standby()
        if self.hvac_mode == HVACMode.OFF:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="kept_off"
            )

    async def async_turn_off(self) -> None:
        """Put the room into standby."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_get_schedule(self) -> dict[str, Any]:
        """Return the phases with day temperature by weekday."""
        return week_to_dict(
            await self.coordinator.async_read_room_schedule(self._room_id)
        )

    async def async_set_schedule(self, **days: list[Phase]) -> None:
        """Replace the phases of some weekdays and keep the others."""
        week = [[] for _ in WEEKDAYS]
        if len(days) < len(WEEKDAYS):
            week = await self.coordinator.async_read_room_schedule(self._room_id)
            if week is None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="unknown_schedule"
                )
        week = [days.get(name, day) for name, day in zip(WEEKDAYS, week, strict=True)]
        if not any(week):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="empty_schedule"
            )
        await self.coordinator.async_set_room_schedule(self._room_id, week)

    async def _async_leave_standby(self) -> None:
        if self.room.is_standby:
            await self.coordinator.async_set_room_standby(self._room_id, False)
