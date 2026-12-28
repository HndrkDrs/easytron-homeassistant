"""Test the actions."""

import probatio as vol
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.easytron.const import DOMAIN
from custom_components.easytron.schedule import WEEKDAYS
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component

from .conftest import ENTRY_DATA, FakeStation, week

TARGET = {"room_id": 1, "temperature": 20}


@pytest.mark.parametrize(
    ("action", "data", "written"),
    [
        (
            "set_room_target_temperature",
            TARGET,
            ("temperature", {"roomid": 1, "temperature": 20.0}),
        ),
        ("network_heal", {}, ("gateway_reorganize", {})),
        ("remove_device", {"device_id": "a"}, ("gateway_removedevice", {"id": "a"})),
        (
            "start_inclusion",
            {},
            ("room_setlearnmode", {"status": 1, "remove_device": "false"}),
        ),
        (
            "start_exclusion",
            {},
            ("room_setlearnmode", {"status": 1, "remove_device": "true"}),
        ),
    ],
)
async def test_actions(
    hass: HomeAssistant,
    station: FakeStation,
    loaded: MockConfigEntry,
    action: str,
    data: dict,
    written: tuple,
) -> None:
    await hass.services.async_call(DOMAIN, action, data, blocking=True)
    await hass.async_block_till_done()
    assert station.writes == [written]
    station.reject_writes = True
    with pytest.raises(HomeAssistantError, match="nope"):
        await hass.services.async_call(DOMAIN, action, data, blocking=True)


async def test_wrong_room(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry
) -> None:
    with pytest.raises(ServiceValidationError, match="ID 9"):
        await hass.services.async_call(
            DOMAIN,
            "set_room_target_temperature",
            {**TARGET, "room_id": 9},
            blocking=True,
        )


async def test_not_loaded(hass: HomeAssistant) -> None:
    """The actions exist without a station, but explain what is wrong."""
    assert await async_setup_component(hass, DOMAIN, {})
    with pytest.raises(ServiceValidationError, match="No matching"):
        await hass.services.async_call(DOMAIN, "network_heal", {}, blocking=True)


async def test_several_stations(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry
) -> None:
    station.serial = "999999999999"
    second = MockConfigEntry(
        domain=DOMAIN,
        unique_id=station.serial,
        data={**ENTRY_DATA, "host": "192.0.2.5"},
    )
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()
    with pytest.raises(ServiceValidationError, match="Several"):
        await hass.services.async_call(DOMAIN, "network_heal", {}, blocking=True)
    await hass.services.async_call(
        DOMAIN, "network_heal", {"config_entry_id": second.entry_id}, blocking=True
    )
    assert station.writes == [("gateway_reorganize", {})]


ROOMS = ["climate.living", "climate.office"]
MORNING = {"from": "06:30", "to": "09:10:00"}
EVENING = {"from": "16:20", "to": "24:00"}


def every_day(*phases: dict) -> dict[str, list]:
    return {day: list(phases) for day in WEEKDAYS}


async def get_schedule(hass: HomeAssistant, entity_id: str) -> dict:
    answer = await hass.services.async_call(
        DOMAIN,
        "get_schedule",
        {"entity_id": entity_id},
        blocking=True,
        return_response=True,
    )
    return answer[entity_id]


async def set_schedule(hass: HomeAssistant, entity_id: str | list, **days) -> None:
    data = {"entity_id": entity_id, **days}
    await hass.services.async_call(DOMAIN, "set_schedule", data, blocking=True)


async def test_read_schedule(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry
) -> None:
    """A change made in the app is there right away."""
    station.schedules[1] = week(("04:00", "12:00"), ("16:30", "20:30"))
    schedule = await get_schedule(hass, "climate.living")
    assert list(schedule) == list(WEEKDAYS)
    assert schedule["sunday"] == [
        {"from": "04:00", "to": "12:00"},
        {"from": "16:30", "to": "20:30"},
    ]
    assert hass.states.get("climate.living").state == "auto"


async def test_change_single_days(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry
) -> None:
    """The other days keep what the base station has stored meanwhile."""
    station.schedules[1] = week(("05:00", "21:00"), kind="L")
    await set_schedule(hass, "climate.living", tuesday=[EVENING, MORNING], sunday=[])
    [(_, written)] = station.writes
    assert (written["roomid"], written["roomname"]) == (1, "Old Living")
    schedule = await get_schedule(hass, "climate.living")
    assert schedule["monday"] == [{"from": "05:00", "to": "21:00", "type": "L"}]
    assert schedule["tuesday"] == [{"from": "06:30", "to": "09:10"}, EVENING]
    assert schedule["sunday"] == []


async def test_copy_to_rooms(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry
) -> None:
    """A whole week can be written even if there was none before."""
    station.schedules[2] = week()
    days = every_day({"from": "07:00", "to": "00:00"})
    await set_schedule(hass, ROOMS, **days)
    for room in ROOMS:
        schedule = await get_schedule(hass, room)
        assert schedule["friday"] == [{"from": "07:00", "to": "24:00"}]


@pytest.mark.parametrize(
    ("days", "error"),
    [
        ({}, "at least one"),
        ({"monday": [MORNING] * 2}, "overlap"),
        ({"monday": [{"from": "09:00", "to": "08:00"}]}, "end after"),
        ({"monday": [{"from": "09:00"}]}, "required"),
        ({"monday": [{**MORNING, "type": "X"}]}, "type"),
        ({"monday": [{"from": "25:00", "to": "26:00"}]}, "time"),
    ],
)
async def test_schedule_input(
    hass: HomeAssistant,
    station: FakeStation,
    loaded: MockConfigEntry,
    days: dict,
    error: str,
) -> None:
    with pytest.raises(vol.Invalid, match=f"(?i){error}"):
        await set_schedule(hass, "climate.living", **days)
    assert station.writes == []


async def test_schedule_errors(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry
) -> None:
    with pytest.raises(ServiceValidationError, match="at least one time"):
        await set_schedule(hass, "climate.living", **every_day())
    station.schedules[1] = week()
    with pytest.raises(ServiceValidationError, match="unknown"):
        await set_schedule(hass, "climate.living", monday=[MORNING])
    assert station.writes == []
    station.ignore_schedule = True
    with pytest.raises(HomeAssistantError, match="different schedule for Living"):
        await set_schedule(hass, "climate.living", **every_day(MORNING))
    station.reject_writes = True
    with pytest.raises(HomeAssistantError, match="nope"):
        await set_schedule(hass, "climate.office", monday=[MORNING])
