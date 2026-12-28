"""Test sensors, numbers, times and buttons."""

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er

from .conftest import DAY, FakeStation, week


@pytest.fixture
async def everything(
    entity_registry_enabled_by_default: None, loaded: MockConfigEntry
) -> MockConfigEntry:
    """Also load what is disabled by default."""
    return loaded


def value(hass: HomeAssistant, entity_id: str) -> str:
    return hass.states.get(entity_id).state


async def test_enabled_by_default(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    """Risky buttons and rarely used values are off until the user wants them."""
    assert {
        entity.entity_id.split(".", 1)[1]
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), loaded.entry_id
        )
        if entity.domain == "button" and not entity.disabled
    } == {"easytron_restart"}
    assert hass.states.get("sensor.easytron_firmware") is None


async def test_sensors(hass: HomeAssistant, everything: MockConfigEntry) -> None:
    expected = {
        "sensor.living_radiator_temperature": "20.5",
        "sensor.living_radiator_battery": "51",
        "sensor.living_radiator_last_contact": "2026-12-24T08:59:00+00:00",
        "sensor.living_radiator_z_wave_node_id": "2",
        "sensor.living_radiator_age_of_last_radio_message": "30",
        "sensor.living_target_temperature": "21.0",
        "sensor.living_min_temperature": "18.0",
        "sensor.living_max_temperature": "28.0",
        "sensor.easytron_devices_without_contact": "0",
        "sensor.easytron_system_errors": "0",
        "sensor.easytron_lowest_battery": "0",
        "sensor.easytron_average_battery": "25.5",
        "sensor.easytron_devices": "4",
        "sensor.easytron_failed_devices": "0",
        "sensor.easytron_controller_state": "0",
        "sensor.easytron_z_wave_home_id": "home",
        "sensor.easytron_firmware": "2.2",
        "sensor.easytron_client_address": "192.0.2.9",
        "sensor.easytron_last_network_reorganization": "2026-12-23T09:00:00+00:00",
        "sensor.easytron_mesh_size": "4",
        "sensor.easytron_devices_with_neighbours": "4",
        "sensor.easytron_directly_connected_devices": "1",
        "sensor.easytron_indirectly_connected_devices": "3",
        "binary_sensor.living_radiator_connectivity": "on",
        "binary_sensor.living_radiator_device_failure": "off",
        "binary_sensor.living_radiator_pairing_complete": "on",
        "binary_sensor.living_standby": "off",
        "binary_sensor.easytron_heating": "unknown",
        "binary_sensor.easytron_all_rooms_in_standby": "off",
        "binary_sensor.easytron_service_mode": "off",
        "binary_sensor.easytron_network_reorganization": "off",
        "binary_sensor.easytron_internet_connection": "unknown",
    }
    assert {entity: value(hass, entity) for entity in expected} == expected
    battery = hass.states.get("sensor.easytron_lowest_battery")
    assert battery.attributes["worst_device"] == "Sensor"
    assert hass.states.get("sensor.range_battery") is None
    assert hass.states.get("sensor.range_temperature") is None


async def test_lost_devices(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, update
) -> None:
    station.ages["a"] = DAY
    station.modules["b"]["isFailed"] = True
    station.modules["c"]["lastResponse"] = -1
    await update()
    assert value(hass, "binary_sensor.living_radiator_connectivity") == "off"
    assert value(hass, "binary_sensor.living_sensor_connectivity") == "off"
    assert value(hass, "binary_sensor.office_floor_connectivity") == "on"
    assert value(hass, "sensor.office_floor_last_contact") == "unknown"
    offline = hass.states.get("sensor.easytron_devices_without_contact")
    assert offline.state == "2"
    assert offline.attributes["devices"] == ["Radiator", "Sensor"]


async def test_heating(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, update
) -> None:
    station.modules["a"]["heatingActive"] = False
    await update()
    assert value(hass, "binary_sensor.easytron_heating") == "off"
    station.rooms[1]["roomstatus"] = 41
    await update()
    assert value(hass, "binary_sensor.easytron_heating") == "on"


async def test_all_rooms_in_standby(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, update
) -> None:
    entity = "binary_sensor.easytron_all_rooms_in_standby"
    station.rooms[1].update(roomstatus=99, desiredTemperature=18)
    station.rooms[2].update(roomstatus=132, desiredTemperature=16)
    await update()
    assert value(hass, entity) == "unknown"
    assert hass.states.get(entity).attributes["unknown_rooms"] == ["Living"]
    station.rooms[1]["roomstatus"] = 137
    await update()
    assert value(hass, entity) == "on"


@pytest.mark.parametrize(
    ("entity", "old", "mode"),
    [
        ("number.living_day_temperature", "21.0", 2),
        ("number.living_night_temperature", "18.0", 1),
    ],
)
async def test_numbers(
    hass: HomeAssistant,
    station: FakeStation,
    loaded: MockConfigEntry,
    entity: str,
    old: str,
    mode: int,
) -> None:
    state = hass.states.get(entity)
    assert state.state == old
    assert (state.attributes["min"], state.attributes["max"]) == (16, 28)
    data = {"entity_id": entity, "value": 19.5}
    await hass.services.async_call("number", "set_value", data, blocking=True)
    await hass.async_block_till_done()
    assert value(hass, entity) == "19.5"
    assert station.writes == [
        ("temperature", {"roomid": 1, "temperature": 19.5, "change_mode": mode})
    ]
    station.reject_writes = True
    with pytest.raises(HomeAssistantError, match="nope"):
        await hass.services.async_call("number", "set_value", data, blocking=True)


async def set_time(hass: HomeAssistant, key: str, time: str) -> None:
    await hass.services.async_call(
        "time",
        "set_value",
        {"entity_id": f"time.living_{key}_start", "time": time},
        blocking=True,
    )
    await hass.async_block_till_done()


async def test_times(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry
) -> None:
    assert value(hass, "time.living_day_start") == "06:00:00"
    assert value(hass, "time.living_night_start") == "14:00:00"
    await set_time(hass, "night", "22:20:00")
    assert value(hass, "time.living_night_start") == "22:20:00"
    await set_time(hass, "night", "00:00:00")
    assert value(hass, "time.living_night_start") == "00:00:00"
    await set_time(hass, "day", "00:00:00")
    state = hass.states.get("time.living_day_start")
    assert state.attributes["always_day_mode"] is True
    written = [(data["from"], data["to"]) for _, data in station.writes]
    assert written == [
        (",".join([start + ",,"] * 7), ",".join([end + ",,"] * 7))
        for start, end in (("06:00", "22:20"), ("06:00", "24:00"), ("00:00", "24:00"))
    ]


async def test_time_errors(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry
) -> None:
    with pytest.raises(ServiceValidationError, match="first time ends"):
        await set_time(hass, "day", "15:00:00")
    assert station.writes == []
    station.ignore_schedule = True
    with pytest.raises(HomeAssistantError, match="different schedule for Living"):
        await set_time(hass, "day", "07:00:00")


async def test_unknown_schedule(
    hass: HomeAssistant, station: FakeStation, entry: MockConfigEntry
) -> None:
    station.schedules = {1: week(), 2: week()}
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert value(hass, "time.living_day_start") == "unknown"
    with pytest.raises(ServiceValidationError, match="unknown"):
        await set_time(hass, "day", "07:00:00")
    assert station.writes == []


@pytest.mark.parametrize(
    ("entity", "request_name", "data"),
    [
        ("restart", "common_admin_system_reboot", {}),
        ("reorganize_z_wave_network", "gateway_reorganize", {}),
        (
            "start_z_wave_inclusion",
            "room_setlearnmode",
            {"status": 1, "remove_device": "false"},
        ),
        (
            "start_z_wave_exclusion",
            "room_setlearnmode",
            {"status": 1, "remove_device": "true"},
        ),
        (
            "stop_inclusion_or_exclusion",
            "room_setlearnmode",
            {"status": 0, "remove_device": "false"},
        ),
    ],
)
async def test_buttons(
    hass: HomeAssistant,
    station: FakeStation,
    everything: MockConfigEntry,
    entity: str,
    request_name: str,
    data: dict,
) -> None:
    target = {"entity_id": f"button.easytron_{entity}"}
    await hass.services.async_call("button", "press", target, blocking=True)
    assert station.writes == [(request_name, data)]
    station.reject_writes = True
    with pytest.raises(HomeAssistantError, match="nope"):
        await hass.services.async_call("button", "press", target, blocking=True)
