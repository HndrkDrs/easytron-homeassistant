"""Test the options and sensors for observing the flow temperature."""

from datetime import UTC, datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.easytron.flow_learner import FlowLearner, Settings
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from .conftest import FakeStation, week
from .test_flow_learner import observe

OPTIONS = {
    "observe_flow": True,
    "flow_target": "sensor.flow_target",
    "outdoor_temperature": "sensor.outdoor",
    "flow_temperature": "sensor.flow",
    "heating_active": "binary_sensor.heating",
    "curve_slope": "number.slope",
    "room_setpoint": "number.setpoint",
    "tolerance": 0.5,
    "excluded_rooms": [],
}
PREFIX = "sensor.easytron_"
SENSORS = {
    "flow_temperature_advice",
    "recommended_flow_temperature",
    "limiting_room",
    "recommended_slope_of_the_heating_curve",
    "recommended_room_temperature_setting",
    "next_warm_up",
    "heat_pump_starts_yesterday",
}


def flow_sensors(hass: HomeAssistant, entry: MockConfigEntry) -> set[str]:
    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    return {e.entity_id.removeprefix(PREFIX) for e in entities} & SENSORS


def value(hass: HomeAssistant, name: str) -> str:
    return hass.states.get(PREFIX + name).state


def attributes(hass: HomeAssistant, name: str) -> dict[str, Any]:
    return hass.states.get(PREFIX + name).attributes


@pytest.fixture
def heat_pump(hass: HomeAssistant) -> None:
    celsius = {"unit_of_measurement": "°C"}
    hass.states.async_set("sensor.flow_target", "33.3", celsius)
    hass.states.async_set("sensor.outdoor", "5", celsius)
    hass.states.async_set("sensor.flow", "95", {"unit_of_measurement": "°F"})
    hass.states.async_set("binary_sensor.heating", "on")
    hass.states.async_set("number.slope", "0.6")
    hass.states.async_set("number.setpoint", "22.5", celsius)


@pytest.fixture
def learned(hass_storage: dict[str, Any], entry: MockConfigEntry) -> FlowLearner:
    """Store five days in which one room was too cold."""
    learner = FlowLearner()
    start = datetime(2026, 12, 19, tzinfo=UTC)
    observe(learner, 5, {"1": 1, "2": 0}, start=start, heating=True, flow=34)
    learner.warm_ups = {"1": [(1.5, 60)] * 3}
    hass_storage[f"easytron.{entry.entry_id}.flow"] = {
        "version": 1,
        "data": learner.as_dict(),
    }
    return learner


@pytest.fixture
async def observing(
    hass: HomeAssistant,
    station: FakeStation,
    entry: MockConfigEntry,
    heat_pump: None,
) -> MockConfigEntry:
    hass.config_entries.async_update_entry(entry, options=OPTIONS)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_off_by_default(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    assert loaded.runtime_data.flow_observer is None
    assert flow_sensors(hass, loaded) == set()


async def test_options(
    hass: HomeAssistant, loaded: MockConfigEntry, heat_pump: None
) -> None:
    result = await hass.config_entries.options.async_init(loaded.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"observe_flow": True, "tolerance": 0.5}
    )
    assert result["errors"] == {
        "flow_target": "required",
        "outdoor_temperature": "required",
    }
    needed = {
        "observe_flow": True,
        "flow_target": "sensor.flow_target",
        "outdoor_temperature": "sensor.outdoor",
        "tolerance": 0.7,
        "excluded_rooms": ["2"],
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], needed
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert loaded.options == needed
    await hass.async_block_till_done()
    # Only sensors that have something to show
    assert flow_sensors(hass, loaded) == {
        "flow_temperature_advice",
        "recommended_flow_temperature",
        "limiting_room",
        "next_warm_up",
    }
    assert value(hass, "flow_temperature_advice") == "collecting"
    assert value(hass, "recommended_flow_temperature") == "unknown"
    assert value(hass, "limiting_room") == "unknown"
    assert value(hass, "next_warm_up") == "unknown"

    result = await hass.config_entries.options.async_init(loaded.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {**needed, "observe_flow": False}
    )
    await hass.async_block_till_done()
    assert flow_sensors(hass, loaded) == set()


async def test_options_without_connection(
    hass: HomeAssistant, station: FakeStation, entry: MockConfigEntry
) -> None:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_loaded"


async def test_advice(
    hass: HomeAssistant, learned: FlowLearner, observing: MockConfigEntry
) -> None:
    assert flow_sensors(hass, observing) == SENSORS
    assert value(hass, "flow_temperature_advice") == "raise"
    assert attributes(hass, "flow_temperature_advice")["days"] == 5
    assert float(value(hass, "recommended_flow_temperature")) == pytest.approx(
        35.1, abs=0.2
    )
    details = attributes(hass, "recommended_flow_temperature")
    assert details["current_target"] == 33.3
    assert details["difference"] == pytest.approx(1.8, abs=0.2)
    assert details["current_curve"]["0 °C"] == pytest.approx(35.9, abs=0.1)
    assert details["recommended_curve"]["0 °C"] == pytest.approx(37.7, abs=0.2)
    assert details["observed_outdoor_temperatures"] == [5, 5]
    assert value(hass, "limiting_room") == "Living"
    assert attributes(hass, "limiting_room")["degrees_below_target"] == {
        "Living": 1,
        "Office": 0,
    }
    assert value(hass, "recommended_slope_of_the_heating_curve") == "0.6"
    assert float(value(hass, "recommended_room_temperature_setting")) == pytest.approx(
        23.7, abs=0.2
    )
    # Stored on 24 December at 0 o'clock, so 23 December is the last full day.
    details = attributes(hass, "heat_pump_starts_yesterday")
    assert value(hass, "heat_pump_starts_yesterday") == "0"
    assert details["date"] == "2026-12-23"
    assert details["heating_hours"] == 24


async def test_next_warm_up(
    hass: HomeAssistant,
    station: FakeStation,
    learned: FlowLearner,
    observing: MockConfigEntry,
    update: Any,
) -> None:
    # It is Thursday, 10 o'clock. Friday starts at 6, the room needs one hour.
    assert value(hass, "next_warm_up") == "2026-12-25T04:00:00+00:00"
    details = attributes(hass, "next_warm_up")
    assert details["room"] == "Living"
    assert details["minutes"] == 60
    assert details["minutes_per_degree"] == {"Living": 40}

    # The second day temperature is higher, so it takes longer.
    station.rooms[1]["desiredTempDay2"] = 23.5
    station.schedules[1] = week(("06:00", "14:00"), kind="L")
    await update(3)
    assert value(hass, "next_warm_up") == "2026-12-25T03:00:00+00:00"

    # Always warm: there is nothing to warm up.
    station.schedules[1] = week(("00:00", "24:00"))
    await update(3)
    assert value(hass, "next_warm_up") == "unknown"
    station.schedules[1] = [None] * 21
    await update(3)
    assert value(hass, "next_warm_up") == "unknown"


async def test_samples(
    hass: HomeAssistant, station: FakeStation, observing: MockConfigEntry, update: Any
) -> None:
    learner = observing.runtime_data.flow_observer.learner
    await update()
    assert learner.rooms.keys() == {"1", "2"}
    assert learner.settings == Settings(0.6, 22.5)
    assert learner.day.deviation.value == pytest.approx(35 - 33.3)
    # Changes by the user do not add samples.
    weight = learner.day.outdoor.weight
    observing.runtime_data.async_update_listeners()
    assert learner.day.outdoor.weight == weight

    # Unusable values of the heat pump are skipped.
    for state in ("unavailable", "nan"):
        hass.states.async_set("sensor.outdoor", state)
        hass.states.async_set("binary_sensor.heating", state)
        await update()
    assert learner.day.outdoor.weight == weight
    hass.states.async_set("sensor.outdoor", "4")
    await update()
    assert learner.day.outdoor.weight > weight
    assert learner._was_heating is True


@pytest.mark.parametrize(
    "change",
    [
        {"roomstatus": 99},
        {"roomstatus": 132, "desiredTemperature": 16},
        {"windowPosition": 1},
        {"cooling": True},
        {"desiredTemperature": None},
    ],
)
async def test_rooms_that_cannot_be_judged(
    station: FakeStation, observing: MockConfigEntry, update: Any, change: dict
) -> None:
    station.rooms[1].update(change)
    await update()
    assert observing.runtime_data.flow_observer.learner.rooms.keys() == {"2"}


async def test_room_without_contact(
    station: FakeStation, learned: FlowLearner, observing: MockConfigEntry, update: Any
) -> None:
    """The last temperature of a silent device may be old."""
    station.ages["b"] = 7200
    await update()
    observer = observing.runtime_data.flow_observer
    assert observer.learner.rooms.keys() == {"2"}
    assert observer.next_warm_up is None


async def test_storage(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    hass_client: ClientSessionGenerator,
    observing: MockConfigEntry,
    update: Any,
    freezer: FrozenDateTimeFactory,
) -> None:
    key = f"easytron.{observing.entry_id}.flow"
    await update(3)
    assert key not in hass_storage
    await update(6)
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass_storage[key]["data"]["day"]["outdoor"]["weight"] > 0

    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, observing)
    assert diagnostics["flow"]["rooms"].keys() == {"1", "2"}

    assert await hass.config_entries.async_unload(observing.entry_id)
    before = hass_storage[key]["data"]["day"]["outdoor"]["weight"]
    assert before == 18
    assert await hass.config_entries.async_remove(observing.entry_id)
    await hass.async_block_till_done()
    assert key not in hass_storage


async def test_restart_while_heat_pump_is_unavailable(
    hass: HomeAssistant, learned: FlowLearner, observing: MockConfigEntry, update: Any
) -> None:
    for name in ("number.slope", "number.setpoint", "sensor.flow_target"):
        hass.states.async_set(name, "unavailable")
    assert await hass.config_entries.async_reload(observing.entry_id)
    await hass.async_block_till_done()
    assert value(hass, "recommended_flow_temperature") == "unknown"
    assert value(hass, "limiting_room") == "Living"
    hass.states.async_set("sensor.flow_target", "33.3")
    await update()
    assert value(hass, "flow_temperature_advice") == "raise"
    learner = observing.runtime_data.flow_observer.learner
    assert learner.settings == Settings(0.6, 22.5)
    assert not learner.day.settings_changed


async def test_setting_that_is_not_selected_any_more(
    hass: HomeAssistant, learned: FlowLearner, observing: MockConfigEntry
) -> None:
    options = {k: v for k, v in OPTIONS.items() if k != "curve_slope"}
    hass.config_entries.async_update_entry(observing, options=options)
    assert await hass.config_entries.async_reload(observing.entry_id)
    await hass.async_block_till_done()
    learner = observing.runtime_data.flow_observer.learner
    assert learner.settings == Settings(None, 22.5)
    assert flow_sensors(hass, observing) == SENSORS - {
        "recommended_slope_of_the_heating_curve"
    }


async def test_room_that_is_gone(
    hass: HomeAssistant, learned: FlowLearner, observing: MockConfigEntry
) -> None:
    observer = observing.runtime_data.flow_observer
    assert observer.room_name("7") == "7"
