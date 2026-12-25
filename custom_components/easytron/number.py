"""Number platform for EASYTRON: day and night temperature per room."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.number import (
    DOMAIN as NUMBER_DOMAIN,
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CHANGE_DAY, CHANGE_NIGHT
from .coordinator import EasytronConfigEntry, RoomState
from .entity import EasytronRoomEntity, async_add_devices_and_rooms

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class EasytronNumberDescription(NumberEntityDescription):
    """Describes a temperature used by the schedule."""

    value_fn: Callable[[RoomState], float | None]
    change_mode: int


NUMBERS = (
    EasytronNumberDescription(
        key="day_temperature",
        translation_key="day_temperature",
        value_fn=lambda room: room.desired_temp_day,
        change_mode=CHANGE_DAY,
    ),
    EasytronNumberDescription(
        key="night_temperature",
        translation_key="night_temperature",
        value_fn=lambda room: room.desired_temp_night,
        change_mode=CHANGE_NIGHT,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EasytronConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the numbers."""
    async_add_devices_and_rooms(
        entry,
        async_add_entities,
        for_room=lambda room: [
            EasytronRoomTemperatureNumber(entry.runtime_data, room, description)
            for description in NUMBERS
        ],
    )


class EasytronRoomTemperatureNumber(EasytronRoomEntity, NumberEntity):
    """The temperature the schedule uses during the day or at night."""

    entity_description: EasytronNumberDescription
    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_step = 0.5
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, room, description) -> None:
        """Initialize the number."""
        super().__init__(coordinator, room, NUMBER_DOMAIN, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | None:
        """Return the temperature."""
        return self.entity_description.value_fn(self.room)

    @property
    def native_min_value(self) -> float:
        """Return the lowest temperature the base station accepts."""
        value = self.room.schedule_temp_min
        return 5.0 if value is None else value

    @property
    def native_max_value(self) -> float:
        """Return the highest temperature the base station accepts."""
        value = self.room.schedule_temp_max
        return 30.0 if value is None else value

    async def async_set_native_value(self, value: float) -> None:
        """Change the temperature."""
        await self.coordinator.async_set_room_temperature(
            self._room_id, value, self.entity_description.change_mode
        )
