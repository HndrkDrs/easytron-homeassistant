"""Test setup, updates and upkeep of devices."""

from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.easytron import async_remove_config_entry_device
from custom_components.easytron.api import EasytronApiError
from custom_components.easytron.const import DOMAIN
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import CONF_HOST, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)

from .conftest import DAY, ENTRY_DATA, HOST, SERIAL, FakeStation

CLIMATE = "climate.living"


def device(hass: HomeAssistant, identifier: str) -> dr.DeviceEntry | None:
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    return next(
        (
            d
            for d in dr.async_entries_for_config_entry(
                dr.async_get(hass), entry.entry_id
            )
            if (DOMAIN, identifier) in d.identifiers
        ),
        None,
    )


async def test_load_and_unload(hass: HomeAssistant, loaded: MockConfigEntry) -> None:
    assert loaded.state is ConfigEntryState.LOADED
    station = device(hass, SERIAL)
    assert station.serial_number == SERIAL
    assert station.sw_version == "2.2"
    assert device(hass, f"{SERIAL}_room_1").via_device_id == station.id
    assert device(hass, f"{SERIAL}_a").model == "Thermostat"
    assert await hass.config_entries.async_unload(loaded.entry_id)
    assert loaded.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get(CLIMATE).state == STATE_UNAVAILABLE


async def test_setup_retries_while_offline(
    hass: HomeAssistant, station: FakeStation, entry: MockConfigEntry
) -> None:
    station.offline = True
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_with_wrong_password(
    hass: HomeAssistant, station: FakeStation, entry: MockConfigEntry
) -> None:
    station.password = "other"
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]


async def test_setup_with_another_station(
    hass: HomeAssistant, station: FakeStation, entry: MockConfigEntry
) -> None:
    station.serial = "999999999999"
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert HOST in entry.reason


async def test_unavailable_is_logged_once(
    hass: HomeAssistant,
    station: FakeStation,
    loaded: MockConfigEntry,
    update,
    caplog: pytest.LogCaptureFixture,
) -> None:
    station.offline = True
    await update(3)
    assert hass.states.get(CLIMATE).state == STATE_UNAVAILABLE
    assert caplog.text.count("Error fetching easytron data") == 1
    station.offline = False
    await update()
    assert hass.states.get(CLIMATE).state == "auto"
    assert caplog.text.count("Fetching easytron data recovered") == 1


async def test_login_has_to_fail_repeatedly_before_asking_again(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, update
) -> None:
    station.password = "other"
    station.reject_sessions = True
    await update(2)
    assert not hass.config_entries.flow.async_progress()
    await update()
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]


async def test_station_without_devices_is_starting(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, update
) -> None:
    modules, station.modules = station.modules, {}
    await update(5)
    assert hass.states.get(CLIMATE).state == STATE_UNAVAILABLE
    assert device(hass, f"{SERIAL}_a")
    station.modules = modules
    await update()
    assert hass.states.get(CLIMATE).state == "auto"


async def test_optional_data_may_be_missing(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, update
) -> None:
    """Rooms and schedules stay known while their service is starting."""
    station.broken = {"gateway_allmodules", "room_switchingtimes_get2", "systemstate"}
    await update(5)
    assert hass.states.get(CLIMATE).state == "auto"
    assert device(hass, f"{SERIAL}_room_1")
    assert hass.states.get("time.living_day_start").state == "06:00:00"


async def test_entities_of_older_versions_are_kept(
    hass: HomeAssistant, station: FakeStation
) -> None:
    """IDs used to contain the host instead of the serial number."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id="[0a1b2c]", data=ENTRY_DATA)
    entry.add_to_hass(hass)
    devices, entities = dr.async_get(hass), er.async_get(hass)
    old = {
        new: devices.async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={(DOMAIN, identifier)}
        )
        for identifier, new in {
            f"system_{HOST}": SERIAL,
            f"{HOST}_a": f"{SERIAL}_a",
            f"{HOST}_room_1": f"{SERIAL}_room_1",
        }.items()
    }
    entity = entities.async_get_or_create(
        "climate",
        DOMAIN,
        f"easytron_{HOST}_room_1",
        config_entry=entry,
        device_id=old[f"{SERIAL}_room_1"].id,
        suggested_object_id="my_name",
    )
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.unique_id == SERIAL
    assert entities.async_get(entity.entity_id).unique_id == f"{SERIAL}_room_1"
    assert hass.states.get("climate.my_name").state == "auto"
    for identifier, before in old.items():
        assert device(hass, identifier).id == before.id


async def test_new_devices_and_rooms_appear(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, update
) -> None:
    station.modules["e"] = station.module("New", "Hall", 6)
    station.ages["e"] = 60
    station.rooms[3] = station.room(3, "Hall")
    station.room_devices[3] = ["e"]
    station.schedules[3] = station.schedules[1]
    await update()
    assert hass.states.get("climate.hall").state != STATE_UNAVAILABLE
    assert hass.states.get("sensor.hall_new_battery")


async def test_removed_devices_disappear(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, update
) -> None:
    module = station.modules.pop("c")
    room = station.rooms.pop(2)
    await update(2)
    assert device(hass, f"{SERIAL}_c")
    assert hass.states.get("climate.office").state == STATE_UNAVAILABLE
    await update()
    assert device(hass, f"{SERIAL}_c") is None
    assert device(hass, f"{SERIAL}_room_2") is None
    assert hass.states.get("climate.office") is None
    assert device(hass, f"{SERIAL}_a")

    station.modules["c"], station.rooms[2] = module, room
    await update()
    assert device(hass, f"{SERIAL}_c")
    assert hass.states.get("climate.office").state == "auto"


async def test_devices_can_be_deleted_by_hand(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, update
) -> None:
    known = device(hass, f"{SERIAL}_c")
    assert not await async_remove_config_entry_device(hass, loaded, known)
    station.modules.pop("c")
    await update()
    assert await async_remove_config_entry_device(hass, loaded, known)


async def test_issue_about_silent_devices(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, update
) -> None:
    issues = ir.async_get(hass)
    issue_id = f"silent_devices_{loaded.entry_id}"
    assert issues.async_get_issue(DOMAIN, issue_id) is None
    station.ages["a"] = 2 * DAY
    station.ages["d"] = 2 * DAY  # mains powered, may be unplugged on purpose
    await update()
    issue = issues.async_get_issue(DOMAIN, issue_id)
    assert issue.translation_placeholders == {
        "count": "1",
        "devices": "- Radiator (Living): 2026-12-22 10:02",
    }
    station.ages["a"] = 60
    await update()
    assert issues.async_get_issue(DOMAIN, issue_id) is None


async def test_diagnostics_contain_no_personal_data(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    station: FakeStation,
    loaded: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    station.broken.add("systemstate")
    monkeypatch.setattr(
        loaded.runtime_data.client,
        "allmodules",
        AsyncMock(side_effect=EasytronApiError),
    )
    result = await get_diagnostics_for_config_entry(hass, hass_client, loaded)
    assert result["counts"] == {"devices": 4, "rooms": 2, "mesh_nodes": 4}
    assert result["dbmodules"]["modules"]["a"]["battery"] == 51
    assert result["allmodules"] == {"error": "EasytronApiError"}
    text = str(result)
    for private in (SERIAL, HOST, ENTRY_DATA["password"], "192.0.2.9", "0a1b2c"):
        assert private not in text
    assert loaded.data[CONF_HOST] == HOST


async def test_incomplete_answers(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, update
) -> None:
    """Values the station leaves out must not break anything."""
    station.modules["a"]["room"] = ""
    station.modules["c"].update(nodeid=None, lastResponse="unknown")
    station.modules["d"]["lastResponse"] = 10**30
    station.rooms[3] = {"id": 3}
    station.rooms[4] = {"id": "?"}
    station.gateway_allmodules = lambda _: {
        "modules": {"rooms": {"1": {"modules": {"a": {}, "x": {}}}, "?": {}}}
    }
    station.room_switchingtimes_get2 = lambda _: {}
    await update(2)
    assert hass.states.get("climate.room_3").state == "unknown"
    limits = hass.states.get("climate.room_3").attributes
    assert (limits["min_temp"], limits["max_temp"]) == (5, 30)
    assert hass.states.get("sensor.office_floor_last_contact").state == "unknown"
    assert hass.states.get("sensor.range_last_contact").state == "unknown"
    assert hass.states.get("climate.living").state == "auto"
