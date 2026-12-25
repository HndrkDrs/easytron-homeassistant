"""Common entity base classes for EASYTRON."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import DOMAIN, MANUFACTURER, MODEL, STALE_UPDATES
from .coordinator import (
    DeviceState,
    EasytronConfigEntry,
    EasytronCoordinator,
    RoomState,
)


@callback
def async_add_devices_and_rooms(
    entry: EasytronConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    *,
    for_device: Callable[[DeviceState], Iterable[Entity]] = lambda _: (),
    for_room: Callable[[RoomState], Iterable[Entity]] = lambda _: (),
) -> None:
    """Add entities for all devices and rooms, also for those that appear later."""
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_new() -> None:
        # Forget what was removed, so it is added again if it comes back.
        known.difference_update(
            [k for k in known if coordinator.missed_updates.get(k, 0) >= STALE_UPDATES]
        )
        entities: list[Entity] = []
        for device in coordinator.data.devices.values():
            if (key := coordinator.device_identifier(device.id)) not in known:
                known.add(key)
                entities.extend(for_device(device))
        for room in coordinator.data.rooms.values():
            if (key := coordinator.room_identifier(room.id)) not in known:
                known.add(key)
                entities.extend(for_room(room))
        if entities:
            async_add_entities(entities)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


def hub_device_details(coordinator: EasytronCoordinator) -> dict[str, Any]:
    """Describe the base station for the device registry."""
    system = coordinator.data.system
    return {
        "identifiers": {(DOMAIN, coordinator.hub_id)},
        "manufacturer": MANUFACTURER,
        "model": MODEL,
        "name": system.name or "EASYTRON",
        "serial_number": coordinator.hub_id,
        "sw_version": system.firmware,
        "configuration_url": f"http://{coordinator.client.host}",
    }


class EasytronEntity(CoordinatorEntity[EasytronCoordinator]):
    """Base for all EASYTRON entities."""

    _attr_has_entity_name = True


class EasytronSystemEntity(EasytronEntity):
    """Base for entities of the base station."""

    def __init__(self, coordinator: EasytronCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.hub_id}_{key}"
        self._attr_device_info = DeviceInfo(**hub_device_details(coordinator))


class EasytronDeviceEntity(EasytronEntity):
    """Base for entities of a Z-Wave device."""

    def __init__(
        self, coordinator: EasytronCoordinator, device: DeviceState, key: str
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._device_id = device.id
        self._last_known = device
        self._attr_unique_id = f"{coordinator.device_identifier(device.id)}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.device_identifier(device.id))},
            manufacturer=MANUFACTURER,
            model=device.type.removesuffix("_bare").capitalize(),
            name=device.name,
            suggested_area=device.room or None,
            via_device_id=coordinator.hub_device_id,
        )

    @property
    def device(self) -> DeviceState:
        """Current state of the device, or the last one if it is gone."""
        self._last_known = self.coordinator.data.devices.get(
            self._device_id, self._last_known
        )
        return self._last_known

    @property
    def available(self) -> bool:
        """Return whether the base station still knows the device."""
        return super().available and self._device_id in self.coordinator.data.devices


class EasytronRoomEntity(EasytronEntity):
    """Base for entities of a heating room."""

    def __init__(
        self,
        coordinator: EasytronCoordinator,
        room: RoomState,
        domain: str,
        key: str | None = None,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._room_id = room.id
        self._last_known = room
        identifier = coordinator.room_identifier(room.id)
        self._attr_unique_id = f"{identifier}_{key}" if key else identifier
        # The default would contain the room twice, as area and as device name.
        self.entity_id = f"{domain}.{slugify(f'{room.name} {key or ""}')}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, identifier)},
            manufacturer=MANUFACTURER,
            model="Room",
            name=room.name,
            suggested_area=room.name,
            via_device_id=coordinator.hub_device_id,
        )

    @property
    def room(self) -> RoomState:
        """Current state of the room, or the last one if it is gone."""
        self._last_known = self.coordinator.data.rooms.get(
            self._room_id, self._last_known
        )
        return self._last_known

    @property
    def available(self) -> bool:
        """Return whether the base station still knows the room."""
        return super().available and self._room_id in self.coordinator.data.rooms
