"""Time platform for EASYTRON: start of day and night per room."""

from __future__ import annotations

from datetime import time as dt_time
from typing import Any

from homeassistant.components.time import DOMAIN as TIME_DOMAIN, TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import EasytronConfigEntry
from .entity import EasytronRoomEntity, async_add_devices_and_rooms
from .schedule import change_window, day_window

PARALLEL_UPDATES = 1

DAY_START = "day_start"
NIGHT_START = "night_start"


def _hours_to_time(hours: float) -> dt_time:
    """Convert float hours to a time; 24 becomes 00:00."""
    minutes = round(hours * 60) % (24 * 60)
    return dt_time(hour=minutes // 60, minute=minutes % 60)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EasytronConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the times."""
    async_add_devices_and_rooms(
        entry,
        async_add_entities,
        for_room=lambda room: [
            EasytronScheduleTime(entry.runtime_data, room, key)
            for key in (DAY_START, NIGHT_START)
        ],
    )


class EasytronScheduleTime(EasytronRoomEntity, TimeEntity):
    """Start of day or night. Shows the first weekday, writes to all weekdays."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, room, key: str) -> None:
        """Initialize the time."""
        super().__init__(coordinator, room, TIME_DOMAIN, key)
        self._key = key
        self._attr_translation_key = key

    @property
    def native_value(self) -> dt_time | None:
        """Return the start time. 00:00 for the night means end of the day."""
        window = day_window(self.room.schedule)
        return _hours_to_time(window[self._key == NIGHT_START]) if window else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Tell whether the room never uses the night temperature."""
        window = day_window(self.room.schedule)
        return {"always_day_mode": None if window is None else window == (0, 24)}

    async def async_set_value(self, value: dt_time) -> None:
        """Change the start time on all weekdays."""
        hours = value.hour + value.minute / 60
        if self._key == NIGHT_START:
            hours = hours or 24.0
        try:
            slots = change_window(self.room.schedule, **{self._key: hours})
        except ValueError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_schedule"
            ) from err
        await self.coordinator.async_set_room_schedule(self._room_id, slots)
