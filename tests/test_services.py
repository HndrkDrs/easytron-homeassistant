"""Test the actions."""

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.easytron.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component

from .conftest import ENTRY_DATA, FakeStation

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
