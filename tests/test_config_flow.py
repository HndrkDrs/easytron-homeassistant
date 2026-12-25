"""Test all ways to set up and change a base station."""

from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.easytron.const import DOMAIN
from homeassistant.config_entries import SOURCE_DHCP, SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .conftest import ENTRY_DATA, HOST, LOGIN, SERIAL, FakeStation

DISCOVERY = DhcpServiceInfo(ip="192.0.2.5", hostname="", macaddress="7cdd90000001")


def break_station(station: FakeStation, error: str) -> None:
    if error == "invalid_auth":
        station.password = "other"
    elif error == "cannot_connect":
        station.offline = True
    else:
        station.version = lambda _: 1 / 0


def repair_station(station: FakeStation) -> None:
    station.password = "secret"
    station.offline = False
    station.__dict__.pop("version", None)


ERRORS = pytest.mark.parametrize("error", ["invalid_auth", "cannot_connect", "unknown"])


async def test_user(hass: HomeAssistant, station: FakeStation) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], ENTRY_DATA
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "EASYTRON"
    assert result["data"] == ENTRY_DATA
    assert result["result"].unique_id == SERIAL
    await hass.async_block_till_done()


@ERRORS
async def test_user_can_correct_errors(
    hass: HomeAssistant, station: FakeStation, error: str
) -> None:
    break_station(station, error)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=ENTRY_DATA
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    repair_station(station)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], ENTRY_DATA
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_user_same_station_twice(
    hass: HomeAssistant, station: FakeStation, entry: MockConfigEntry
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={**ENTRY_DATA, CONF_HOST: "192.0.2.5"},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@ERRORS
async def test_discovery(hass: HomeAssistant, station: FakeStation, error: str) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=DISCOVERY
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "discovery_confirm"
    break_station(station, error)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], LOGIN)
    assert result["errors"] == {"base": error}
    repair_station(station)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], LOGIN)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_HOST: DISCOVERY.ip, **LOGIN}
    assert result["result"].unique_id == SERIAL
    await hass.async_block_till_done()


async def test_discovery_updates_address(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=DISCOVERY
    )
    assert result["reason"] == "already_configured"
    assert loaded.data[CONF_HOST] == DISCOVERY.ip
    await hass.async_block_till_done()


async def test_discovery_of_entry_without_serial(
    hass: HomeAssistant, station: FakeStation
) -> None:
    """An entry of an older version that is not migrated yet."""
    MockConfigEntry(
        domain=DOMAIN, unique_id="[0a1b2c]", data={**ENTRY_DATA, CONF_HOST: "192.0.2.5"}
    ).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=DISCOVERY
    )
    assert result["reason"] == "already_configured"


async def test_discovery_of_something_else(
    hass: HomeAssistant, station: FakeStation
) -> None:
    station.offline = True
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=DISCOVERY
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


@ERRORS
async def test_reauth(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, error: str
) -> None:
    result = await loaded.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    break_station(station, error)
    login = {**LOGIN, CONF_PASSWORD: "new"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], login)
    assert result["errors"] == {"base": error}
    repair_station(station)
    station.password = "new"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], login)
    assert result["reason"] == "reauth_successful"
    assert loaded.data == {CONF_HOST: HOST, **login}
    await hass.async_block_till_done()


@ERRORS
async def test_reconfigure(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry, error: str
) -> None:
    result = await loaded.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    break_station(station, error)
    data = {**ENTRY_DATA, CONF_HOST: "192.0.2.5"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result["errors"] == {"base": error}
    repair_station(station)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result["reason"] == "reconfigure_successful"
    assert loaded.data == data
    await hass.async_block_till_done()


async def test_reconfigure_with_another_station(
    hass: HomeAssistant, station: FakeStation, loaded: MockConfigEntry
) -> None:
    result = await loaded.start_reconfigure_flow(hass)
    station.serial = "999999999999"
    with patch("custom_components.easytron.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], ENTRY_DATA
        )
    assert result["reason"] == "wrong_device"
    assert loaded.unique_id == SERIAL
