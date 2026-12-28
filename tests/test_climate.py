"""Test the thermostats."""

from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .conftest import DAY, FakeStation, week

LIVING, OFFICE = "climate.living", "climate.office"
pytestmark = pytest.mark.usefixtures("loaded")


async def call(hass: HomeAssistant, action: str, entity: Any = LIVING, **data: Any):
    await hass.services.async_call(
        CLIMATE_DOMAIN, action, {"entity_id": entity, **data}, blocking=True
    )
    await hass.async_block_till_done()


def living(hass: HomeAssistant) -> State:
    return hass.states.get(LIVING)


def modes(hass: HomeAssistant) -> list[str]:
    return [hass.states.get(entity).state for entity in (LIVING, OFFICE)]


@pytest.mark.parametrize(
    ("status", "target", "mode"),
    [
        (121, 21, "auto"),
        (122, 18, "auto"),
        (131, 21.5, "heat"),
        (42, 18, "auto"),
        (51, 21, "heat"),
        (132, 18, "off"),
        (137, None, "off"),
        (99, 22, "heat"),
        (99, 21, "auto"),
        (99, None, "off"),
        (99, 16, "off"),
    ],
)
async def test_mode(
    hass: HomeAssistant,
    station: FakeStation,
    update,
    status: int,
    target: float | None,
    mode: str,
) -> None:
    station.rooms[1].update(roomstatus=status, desiredTemperature=target)
    await update()
    assert living(hass).state == mode


async def test_unknown_mode(hass: HomeAssistant, station: FakeStation, update) -> None:
    station.rooms[1].update(roomstatus=99)
    station.schedules[1] = [None] * 21
    station.rooms[2].update(roomstatus=99)
    await update(3)
    assert living(hass).state in ("auto", "unknown")


async def test_values(hass: HomeAssistant, station: FakeStation, update) -> None:
    station.modules["a"]["desiredTemperature"] = 20
    station.ages["a"] = DAY
    await update()
    attributes = living(hass).attributes
    assert attributes["current_temperature"] == 20.5
    assert attributes["temperature"] == 21
    assert (attributes["min_temp"], attributes["max_temp"]) == (18, 28)
    assert attributes["target_temp_step"] == 0.5
    assert attributes["preset_mode"] == "comfort"
    assert attributes["waiting_for_thermostats"] == ["Radiator"]
    assert attributes["offline_thermostats"] == ["Radiator"]
    assert "hvac_action" not in attributes


async def test_measured_by_the_devices(
    hass: HomeAssistant, station: FakeStation, update
) -> None:
    station.rooms[1]["actualTemperature"] = None
    station.modules["b"]["currentTemperature"] = 19
    await update()
    assert living(hass).attributes["current_temperature"] == 19
    station.modules["b"]["currentTemperature"] = "unknown"
    await update()
    assert living(hass).attributes["current_temperature"] == 20.5
    station.modules["a"]["currentTemperature"] = "unknown"
    await update()
    assert living(hass).attributes["current_temperature"] is None


@pytest.mark.parametrize(
    ("status", "action"),
    [(41, "heating"), (81, "cooling"), (132, "off"), (121, None), (99, None)],
)
async def test_action_from_room_status(
    hass: HomeAssistant, station: FakeStation, update, status: int, action: str | None
) -> None:
    station.rooms[1]["roomstatus"] = status
    await update()
    assert living(hass).attributes.get("hvac_action") == action


@pytest.mark.parametrize(("flag", "action"), [(True, "heating"), (False, "idle")])
async def test_action_from_thermostats(
    hass: HomeAssistant, station: FakeStation, update, flag: bool, action: str
) -> None:
    station.modules["a"]["instances"] = [{"heatingActive": flag}]
    await update()
    assert living(hass).attributes["hvac_action"] == action


async def test_open_window(hass: HomeAssistant, station: FakeStation, update) -> None:
    assert living(hass).attributes["window_open"] is False
    station.rooms[1]["roomstatus"] = 138
    await update()
    assert living(hass).attributes["window_open"] is True


async def test_presets(hass: HomeAssistant, station: FakeStation, update) -> None:
    await call(hass, "set_preset_mode", preset_mode="sleep")
    assert living(hass).attributes["preset_mode"] == "sleep"
    await call(hass, "set_preset_mode", preset_mode="comfort")
    assert living(hass).attributes["preset_mode"] == "comfort"
    await call(hass, "set_temperature", temperature=23.5)
    assert living(hass).attributes["preset_mode"] is None
    assert [data["temperature"] for _, data in station.writes] == [18, 21, 23.5]
    station.rooms[1]["desiredTempNight"] = None
    await update()
    with pytest.raises(ServiceValidationError, match="no temperature"):
        await call(hass, "set_preset_mode", preset_mode="sleep")


@pytest.mark.parametrize(
    ("now", "expected"),
    [("2026-12-24T09:00:00+00:00", 21), ("2026-12-24T19:00:00+00:00", 18)],
)
async def test_auto_returns_to_schedule(
    hass: HomeAssistant, station: FakeStation, update, freezer, now: str, expected: int
) -> None:
    station.rooms[1].update(roomstatus=131, desiredTemperature=23)
    freezer.move_to(now)
    await update()
    await call(hass, "set_hvac_mode", hvac_mode="auto")
    assert station.writes == [("temperature", {"roomid": 1, "temperature": expected})]


async def test_auto_with_second_day_temperature(
    hass: HomeAssistant, station: FakeStation, update
) -> None:
    station.rooms[1].update(roomstatus=131, desiredTemperature=23, desiredTempDay2=19)
    station.schedules[1] = week(("06:00", "14:00"), kind="L")
    await update(3)
    await call(hass, "set_hvac_mode", hvac_mode="auto")
    assert station.writes == [("temperature", {"roomid": 1, "temperature": 19})]


async def test_auto_needs_a_schedule(
    hass: HomeAssistant, station: FakeStation, entry: MockConfigEntry
) -> None:
    station.rooms[1].update(roomstatus=131, desiredTemperature=23)
    station.schedules[1] = [None] * 21
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError, match="schedule"):
        await call(hass, "set_hvac_mode", hvac_mode="auto")


async def test_errors_are_visible(hass: HomeAssistant, station: FakeStation) -> None:
    with pytest.raises(ServiceValidationError, match="target temperature"):
        await call(hass, "set_hvac_mode", hvac_mode="heat")
    station.reject_writes = True
    with pytest.raises(HomeAssistantError, match="nope"):
        await call(hass, "set_temperature", temperature=20)
    with pytest.raises(HomeAssistantError, match="nope"):
        await call(hass, "turn_off")
    station.reject_sessions = True
    with pytest.raises(HomeAssistantError, match="login"):
        await call(hass, "set_temperature", temperature=20)
    station.offline = True
    with pytest.raises(HomeAssistantError, match="offline"):
        await call(hass, "set_temperature", temperature=20)


async def test_off_and_on_leave_other_rooms_alone(
    hass: HomeAssistant, station: FakeStation
) -> None:
    await call(hass, "turn_off")
    await call(hass, "set_hvac_mode", hvac_mode="off")  # already off
    assert modes(hass) == ["off", "auto"]
    await call(hass, "turn_off", OFFICE)
    assert modes(hass) == ["off", "off"]
    await call(hass, "turn_on")
    assert modes(hass) == ["auto", "off"]
    await call(hass, "set_temperature", OFFICE, temperature=22)
    scenes = [data.get("rooms", "-") for name, data in station.writes[:-1]]
    assert scenes == ["[1]", "-", "[1,2]", "-", "[2]", "-"]
    assert station.writes[-1] == ("temperature", {"roomid": 2, "temperature": 22.0})


async def test_all_rooms_at_once(hass: HomeAssistant, station: FakeStation) -> None:
    await call(hass, "turn_off", [LIVING, OFFICE])
    assert modes(hass) == ["off", "off"]
    await call(hass, "turn_on", [LIVING, OFFICE])
    assert modes(hass) == ["auto", "auto"]


async def test_auto_ends_standby(hass: HomeAssistant, station: FakeStation) -> None:
    await call(hass, "turn_off")
    await call(hass, "set_hvac_mode", hvac_mode="auto")
    assert modes(hass) == ["auto", "auto"]


async def test_faulty_room(hass: HomeAssistant, station: FakeStation, update) -> None:
    station.rooms[2]["roomstatus"] = 99
    await update()
    await call(hass, "turn_off", OFFICE)
    assert modes(hass) == ["auto", "off"]
    await call(hass, "turn_on", OFFICE)
    assert modes(hass) == ["auto", "auto"]


async def test_wrong_rooms_are_reported(
    hass: HomeAssistant, station: FakeStation
) -> None:
    station.ignore_standby_rooms = True
    with pytest.raises(HomeAssistantError, match="Office"):
        await call(hass, "turn_off")


async def test_summer_operation_keeps_rooms_off(
    hass: HomeAssistant, station: FakeStation, update
) -> None:
    station.rooms[1]["roomstatus"] = 137
    await update()
    with pytest.raises(ServiceValidationError, match="keeps this room off"):
        await call(hass, "turn_on")
