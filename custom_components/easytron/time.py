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
from .schedule import END_OF_DAY, change_window, day_window, parse_week

PARALLEL_UPDATES = 1

DAY_START = "day_start"
NIGHT_START = "night_start"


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
        window = day_window(parse_week(self.room.schedule))
        if window is None:
            return None
        minutes = window[self._key == NIGHT_START] % END_OF_DAY
        return dt_time(hour=minutes // 60, minute=minutes % 60)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Tell whether the room never uses the night temperature."""
        week = parse_week(self.room.schedule)
        if week is None:
            return {"always_day_mode": None}
        return {"always_day_mode": [p[:2] for p in week[0]] == [(0, END_OF_DAY)]}

    async def async_set_value(self, value: dt_time) -> None:
        """Change the start time on all weekdays."""
        minutes = value.hour * 60 + value.minute
        if self._key == NIGHT_START:
            minutes = minutes or END_OF_DAY
        week = await self.coordinator.async_read_room_schedule(self._room_id)
        if week is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="unknown_schedule"
            )
        try:
            week = change_window(week, **{self._key: minutes})
        except ValueError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_schedule"
            ) from err
        await self.coordinator.async_set_room_schedule(self._room_id, week)
