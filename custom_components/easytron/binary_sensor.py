"""Binary sensor platform for EASYTRON."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    DOMAIN as BINARY_SENSOR_DOMAIN,
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ROOMSTATUS_HEATING_OFFSET
from .coordinator import DeviceState, EasytronConfigEntry, EasytronData, RoomState
from .entity import (
    EasytronDeviceEntity,
    EasytronRoomEntity,
    EasytronSystemEntity,
    async_add_devices_and_rooms,
)

# The coordinator reads all data at once.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class DeviceBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a binary sensor of a Z-Wave device."""

    value_fn: Callable[[DeviceState], bool | None]


@dataclass(frozen=True, kw_only=True)
class RoomBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a binary sensor of a room."""

    value_fn: Callable[[RoomState], bool | None]


@dataclass(frozen=True, kw_only=True)
class SystemBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a binary sensor of the base station."""

    value_fn: Callable[[EasytronData], bool | None]
    attributes_fn: Callable[[EasytronData], dict[str, Any]] | None = None


def _is_heating(data: EasytronData) -> bool | None:
    """Return None if nothing reports a heat demand at all."""
    if any(
        room.status_offset == ROOMSTATUS_HEATING_OFFSET for room in data.rooms.values()
    ):
        return True
    flags = [d.calls_for_heat for d in data.devices.values()]
    return True if True in flags else False if False in flags else None


def _all_rooms_standby(data: EasytronData) -> bool | None:
    states = [room.is_standby for room in data.rooms.values()]
    if False in states:
        return False
    return True if states and None not in states else None


DEVICE_BINARY_SENSORS = (
    DeviceBinarySensorDescription(
        key="online",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda device: device.is_online,
    ),
    DeviceBinarySensorDescription(
        key="failed",
        translation_key="failed",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda device: device.is_failed,
    ),
    DeviceBinarySensorDescription(
        key="interview_complete",
        translation_key="interview_complete",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda device: device.interview_done,
    ),
)

ROOM_BINARY_SENSORS = (
    RoomBinarySensorDescription(
        key="standby",
        translation_key="standby",
        value_fn=lambda room: room.is_standby,
    ),
)

SYSTEM_BINARY_SENSORS = (
    SystemBinarySensorDescription(
        key="heating_active",
        translation_key="heating_active",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=_is_heating,
    ),
    SystemBinarySensorDescription(
        key="all_rooms_standby",
        translation_key="all_rooms_standby",
        value_fn=_all_rooms_standby,
        attributes_fn=lambda data: {
            "standby_rooms": [r.name for r in data.rooms.values() if r.is_standby],
            "active_rooms": [
                r.name for r in data.rooms.values() if r.is_standby is False
            ],
            "unknown_rooms": [
                r.name for r in data.rooms.values() if r.is_standby is None
            ],
        },
    ),
    SystemBinarySensorDescription(
        key="maintenance",
        translation_key="maintenance",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.system.on_maintenance,
    ),
    SystemBinarySensorDescription(
        key="reorg_running",
        translation_key="network_heal_running",
        device_class=BinarySensorDeviceClass.RUNNING,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.system.reorganization_running,
    ),
    SystemBinarySensorDescription(
        key="internet",
        translation_key="internet",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.system.internet,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EasytronConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        EasytronSystemBinarySensor(coordinator, description)
        for description in SYSTEM_BINARY_SENSORS
    )
    async_add_devices_and_rooms(
        entry,
        async_add_entities,
        for_device=lambda device: [
            EasytronDeviceBinarySensor(coordinator, device, description)
            for description in DEVICE_BINARY_SENSORS
        ],
        for_room=lambda room: [
            EasytronRoomBinarySensor(coordinator, room, description)
            for description in ROOM_BINARY_SENSORS
        ],
    )


class EasytronDeviceBinarySensor(EasytronDeviceEntity, BinarySensorEntity):
    """A binary sensor of a Z-Wave device."""

    entity_description: DeviceBinarySensorDescription

    def __init__(self, coordinator, device, description) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, device, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the state."""
        return self.entity_description.value_fn(self.device)


class EasytronRoomBinarySensor(EasytronRoomEntity, BinarySensorEntity):
    """A binary sensor of a room."""

    entity_description: RoomBinarySensorDescription

    def __init__(self, coordinator, room, description) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, room, BINARY_SENSOR_DOMAIN, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the state."""
        return self.entity_description.value_fn(self.room)


class EasytronSystemBinarySensor(EasytronSystemEntity, BinarySensorEntity):
    """A binary sensor of the base station."""

    entity_description: SystemBinarySensorDescription

    def __init__(self, coordinator, description) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the state."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return more details if there are any."""
        attributes_fn = self.entity_description.attributes_fn
        return attributes_fn(self.coordinator.data) if attributes_fn else None
