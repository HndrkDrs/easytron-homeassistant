"""Sensor platform for EASYTRON."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    DOMAIN as SENSOR_DOMAIN,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    MATCH_ALL,
    PERCENTAGE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .const import (
    BATTERY_TYPES,
    CONF_CURVE_SLOPE,
    CONF_HEATING,
    CONF_ROOM_SETPOINT,
    DOMAIN,
    TYPE_REPEATER,
)
from .coordinator import (
    DeviceState,
    EasytronConfigEntry,
    EasytronCoordinator,
    EasytronData,
    RoomState,
)
from .entity import (
    EasytronDeviceEntity,
    EasytronRoomEntity,
    EasytronSystemEntity,
    async_add_devices_and_rooms,
)
from .flow_learner import VERDICTS, Line
from .flow_observer import FlowObserver

# The coordinator reads all data at once.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class DeviceSensorDescription(SensorEntityDescription):
    """Describes a sensor of a Z-Wave device."""

    value_fn: Callable[[DeviceState], StateType | datetime]
    attributes_fn: Callable[[DeviceState], dict[str, Any]] | None = None
    exists_fn: Callable[[DeviceState], bool] = lambda _: True


@dataclass(frozen=True, kw_only=True)
class RoomSensorDescription(SensorEntityDescription):
    """Describes a sensor of a room."""

    value_fn: Callable[[RoomState], StateType]


@dataclass(frozen=True, kw_only=True)
class SystemSensorDescription(SensorEntityDescription):
    """Describes a sensor of the base station."""

    value_fn: Callable[[EasytronData], StateType | datetime]
    attributes_fn: Callable[[EasytronData], dict[str, Any]] | None = None


@dataclass(frozen=True, kw_only=True)
class FlowSensorDescription(SensorEntityDescription):
    """Describes a sensor about the observed flow temperature."""

    value_fn: Callable[[FlowObserver], StateType | datetime]
    attributes_fn: Callable[[FlowObserver], dict[str, Any]] | None = None
    # Option without which there is nothing to show
    option: str | None = None


def _radio_frame_age(device: DeviceState) -> int | None:
    if device.last_radio_frame is None:
        return None
    return max(0, int(dt_util.utcnow().timestamp() - device.last_radio_frame))


def _batteries(data: EasytronData) -> list[tuple[int, str]]:
    return [
        (device.battery, device.name)
        for device in data.devices.values()
        if device.battery is not None and device.type in BATTERY_TYPES
    ]


def _average_battery(data: EasytronData) -> float | None:
    levels = [level for level, _ in _batteries(data)]
    return round(sum(levels) / len(levels), 1) if levels else None


def _names(data: EasytronData, nodes: set[int]) -> list[str]:
    return [d.name for d in data.devices.values() if d.node_id in nodes]


def _direct_nodes(data: EasytronData) -> set[int]:
    return {node for node, neighbours in data.mesh.items() if 1 in neighbours}


def _routed_nodes(data: EasytronData) -> set[int]:
    return {
        node
        for node, neighbours in data.mesh.items()
        if neighbours and 1 not in neighbours
    }


DEVICE_SENSORS = (
    DeviceSensorDescription(
        key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda device: device.current_temperature,
        exists_fn=lambda device: device.type != TYPE_REPEATER,
    ),
    DeviceSensorDescription(
        key="battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda device: device.battery,
        exists_fn=lambda device: device.type in BATTERY_TYPES,
    ),
    DeviceSensorDescription(
        key="last_seen",
        translation_key="last_seen",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda device: device.last_response,
    ),
    DeviceSensorDescription(
        key="nodeid",
        translation_key="node_id",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda device: device.node_id,
    ),
    DeviceSensorDescription(
        key="signal_age",
        translation_key="signal_age",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=_radio_frame_age,
        attributes_fn=lambda device: {
            "neighbours": device.neighbours,
            "neighbour_count": len(device.neighbours),
        },
    ),
)

ROOM_SENSORS = (
    # Home Assistant keeps long-term statistics of sensors, but not of the target
    # of a thermostat.
    RoomSensorDescription(
        key="target_temperature",
        translation_key="target_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda room: room.desired_temperature,
    ),
    # Read-only: neither the web interface nor the app can change these.
    RoomSensorDescription(
        key="min_temperature",
        translation_key="min_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda room: room.min_temperature,
    ),
    RoomSensorDescription(
        key="max_temperature",
        translation_key="max_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda room: room.max_temperature,
    ),
)

SYSTEM_SENSORS = (
    SystemSensorDescription(
        key="offline_devices",
        translation_key="offline_devices",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: sum(not d.is_online for d in data.devices.values()),
        attributes_fn=lambda data: {
            "devices": [d.name for d in data.devices.values() if not d.is_online]
        },
    ),
    SystemSensorDescription(
        key="system_errors",
        translation_key="system_errors",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: len(data.system.errors),
        attributes_fn=lambda data: {"errors": data.system.errors},
    ),
    SystemSensorDescription(
        key="min_battery",
        translation_key="min_battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: min(_batteries(data), default=(None,))[0],
        attributes_fn=lambda data: {
            "worst_device": min(_batteries(data), default=(None, None))[1]
        },
    ),
    SystemSensorDescription(
        key="average_battery",
        translation_key="average_battery",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=_average_battery,
    ),
    SystemSensorDescription(
        key="total_devices",
        translation_key="total_devices",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: len(data.devices),
    ),
    SystemSensorDescription(
        key="failed_devices",
        translation_key="failed_devices",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: sum(d.is_failed for d in data.devices.values()),
    ),
    SystemSensorDescription(
        key="controller_state",
        translation_key="controller_state",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.system.controller_state,
    ),
    SystemSensorDescription(
        key="homeid",
        translation_key="home_id",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.system.home_id,
    ),
    SystemSensorDescription(
        key="firmware",
        translation_key="firmware",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.system.firmware,
    ),
    SystemSensorDescription(
        key="remote_ip",
        translation_key="client_address",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.system.remote_address,
    ),
    SystemSensorDescription(
        key="reorg_last_run",
        translation_key="network_heal_last_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.system.reorganization_start_time,
    ),
    SystemSensorDescription(
        key="mesh_size",
        translation_key="mesh_size",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: len(data.mesh),
    ),
    SystemSensorDescription(
        key="mesh_built",
        translation_key="mesh_built",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: sum(bool(n) for n in data.mesh.values()),
    ),
    SystemSensorDescription(
        key="direct_nodes",
        translation_key="direct_nodes",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: len(_direct_nodes(data)),
        attributes_fn=lambda data: {"devices": _names(data, _direct_nodes(data))},
    ),
    SystemSensorDescription(
        key="routed_nodes",
        translation_key="routed_nodes",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data: len(_routed_nodes(data)),
        attributes_fn=lambda data: {"devices": _names(data, _routed_nodes(data))},
    ),
)


def _round(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


def _curve(line: Line | None) -> dict[str, float] | None:
    """Return the flow temperature at some outdoor temperatures."""
    if line is None:
        return None
    return {f"{outdoor} °C": round(line.at(outdoor), 1) for outdoor in (-10, 0, 10)}


def _flow_details(observer: FlowObserver) -> dict[str, Any]:
    advice = observer.advice
    return {
        "current_target": _round(observer.flow_target),
        "difference": _round(advice.difference),
        "current_curve": _curve(advice.current_curve),
        "recommended_curve": _curve(advice.recommended_curve),
        "slope_learned": advice.slope_learned,
        "observed_outdoor_temperatures": [round(t, 1) for t in advice.outdoor_range]
        if advice.outdoor_range
        else None,
    }


def _limiting_room(observer: FlowObserver) -> str | None:
    room = next(iter(observer.advice.shortages), None)
    return observer.room_name(room) if room else None


def _heating_details(observer: FlowObserver) -> dict[str, Any]:
    if (day := observer.learner.last_day) is None:
        return {}
    return {
        "date": day.date,
        "heating_hours": _round((day.heating_minutes or 0) / 60),
        "mean_deviation_from_target": _round(day.deviation.value),
    }


def _warm_up_details(observer: FlowObserver) -> dict[str, Any]:
    warm_up = observer.next_warm_up
    return {
        "room": warm_up.room if warm_up else None,
        "minutes": round(warm_up.duration.total_seconds() / 60) if warm_up else None,
        "minutes_per_degree": {
            observer.room_name(room): round(observer.learner.minutes_per_degree(room))
            for room in observer.learner.warm_ups
        },
    }


FLOW_SENSORS = (
    FlowSensorDescription(
        key="flow_advice",
        translation_key="flow_advice",
        device_class=SensorDeviceClass.ENUM,
        options=VERDICTS,
        value_fn=lambda observer: observer.advice.verdict,
        attributes_fn=lambda observer: {"days": observer.advice.days},
    ),
    FlowSensorDescription(
        key="recommended_flow_temperature",
        translation_key="recommended_flow_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda observer: _round(observer.advice.flow),
        attributes_fn=_flow_details,
    ),
    FlowSensorDescription(
        key="limiting_room",
        translation_key="limiting_room",
        value_fn=_limiting_room,
        attributes_fn=lambda observer: {
            "degrees_below_target": {
                observer.room_name(room): round(shortage, 2)
                for room, shortage in observer.advice.shortages.items()
            }
        },
    ),
    FlowSensorDescription(
        key="recommended_curve_slope",
        translation_key="recommended_curve_slope",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        option=CONF_CURVE_SLOPE,
        value_fn=lambda observer: observer.advice.settings.slope,
    ),
    FlowSensorDescription(
        key="recommended_room_setpoint",
        translation_key="recommended_room_setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        option=CONF_ROOM_SETPOINT,
        value_fn=lambda observer: observer.advice.settings.room_setpoint,
    ),
    FlowSensorDescription(
        key="next_warm_up",
        translation_key="next_warm_up",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda observer: (
            warm_up.start if (warm_up := observer.next_warm_up) else None
        ),
        attributes_fn=_warm_up_details,
    ),
    FlowSensorDescription(
        key="heating_starts",
        translation_key="heating_starts",
        state_class=SensorStateClass.MEASUREMENT,
        option=CONF_HEATING,
        value_fn=lambda observer: (
            observer.learner.last_day.starts if observer.learner.last_day else None
        ),
        attributes_fn=_heating_details,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EasytronConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        EasytronSystemSensor(coordinator, description) for description in SYSTEM_SENSORS
    )
    _add_flow_sensors(hass, coordinator, async_add_entities)
    async_add_devices_and_rooms(
        entry,
        async_add_entities,
        for_device=lambda device: [
            EasytronDeviceSensor(coordinator, device, description)
            for description in DEVICE_SENSORS
            if description.exists_fn(device)
        ],
        for_room=lambda room: [
            EasytronRoomSensor(coordinator, room, description)
            for description in ROOM_SENSORS
        ],
    )


def _add_flow_sensors(
    hass: HomeAssistant,
    coordinator: EasytronCoordinator,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors that fit to the options and remove the other ones."""
    registry = er.async_get(hass)
    observer = coordinator.flow_observer
    for description in FLOW_SENSORS:
        if observer and (
            description.option is None or observer.options.get(description.option)
        ):
            async_add_entities([EasytronFlowSensor(coordinator, observer, description)])
        elif entity_id := registry.async_get_entity_id(
            SENSOR_DOMAIN, DOMAIN, f"{coordinator.hub_id}_{description.key}"
        ):
            registry.async_remove(entity_id)


class EasytronDeviceSensor(EasytronDeviceEntity, SensorEntity):
    """A sensor of a Z-Wave device."""

    entity_description: DeviceSensorDescription

    def __init__(self, coordinator, device, description) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> StateType | datetime:
        """Return the value."""
        return self.entity_description.value_fn(self.device)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return more details if there are any."""
        attributes_fn = self.entity_description.attributes_fn
        return attributes_fn(self.device) if attributes_fn else None


class EasytronRoomSensor(EasytronRoomEntity, SensorEntity):
    """A sensor of a room."""

    entity_description: RoomSensorDescription

    def __init__(self, coordinator, room, description) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, room, SENSOR_DOMAIN, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> StateType:
        """Return the value."""
        return self.entity_description.value_fn(self.room)


class EasytronSystemSensor(EasytronSystemEntity, SensorEntity):
    """A sensor of the base station."""

    entity_description: SystemSensorDescription

    def __init__(self, coordinator, description) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> StateType | datetime:
        """Return the value."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return more details if there are any."""
        attributes_fn = self.entity_description.attributes_fn
        return attributes_fn(self.coordinator.data) if attributes_fn else None


class EasytronFlowSensor(EasytronSystemEntity, SensorEntity):
    """A sensor about the observed flow temperature."""

    entity_description: FlowSensorDescription
    _unrecorded_attributes = frozenset({MATCH_ALL})

    def __init__(
        self,
        coordinator: EasytronCoordinator,
        observer: FlowObserver,
        description: FlowSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._observer = observer

    @property
    def native_value(self) -> StateType | datetime:
        """Return the value."""
        return self.entity_description.value_fn(self._observer)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return more details if there are any."""
        attributes_fn = self.entity_description.attributes_fn
        return attributes_fn(self._observer) if attributes_fn else None
