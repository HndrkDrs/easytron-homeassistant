"""Test the HTTP client."""

from aiohttp import ClientError
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.easytron.api import (
    EasytronApiError,
    EasytronAuthError,
    EasytronClient,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .conftest import HOST, SERIAL, FakeStation

URL = f"http://{HOST}"


@pytest.fixture
async def client(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> EasytronClient:
    return EasytronClient(
        f"{URL}:80/", "Expert", "secret", async_get_clientsession(hass)
    )


async def test_decrypts_session_token(client: EasytronClient) -> None:
    """Compare with a token created by another library (pycryptodome)."""
    assert client._decrypt("P3c9HO7mTDlf6PKzg63urA==") == "session"


async def test_signature(client: EasytronClient) -> None:
    """Parameters are sorted, lists of one entry have no brackets."""
    params = {"b": [1, 2], "a": "x", "c": [3], "d": None}
    # md5("a=x|b=[1,2]|c=3|token")
    assert client._sign("token", params) == "e1155d6c48b670bd28be4be875d2e1ae"


async def test_http_requests(
    client: EasytronClient, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.post(f"{URL}:80/api/version", json={"sysinfo_serial_number": SERIAL})
    assert client.host == HOST
    assert await client.identify() == SERIAL
    await client._post_json("/api/version", {"list": [1, 2], "none": None, "one": 1})
    assert aioclient_mock.mock_calls[-1][2] == [
        ("list[]", "1"),
        ("list[]", "2"),
        ("one", "1"),
    ]


@pytest.mark.parametrize(
    "answer",
    [
        {"text": "<html>"},
        {"text": "[1]"},
        {"content": b"\xff"},
        {"exc": TimeoutError},
        {"exc": ClientError},
    ],
)
async def test_unusable_answers(
    client: EasytronClient, aioclient_mock: AiohttpClientMocker, answer: dict
) -> None:
    aioclient_mock.post(f"{URL}:80/api/version", **answer)
    with pytest.raises(EasytronApiError):
        await client.identify()


async def test_mesh_requests(
    client: EasytronClient, aioclient_mock: AiohttpClientMocker
) -> None:
    run = f"{URL}:8083/ZWaveAPI/Run"
    aioclient_mock.get(
        f"{run}/JSON.stringify(zway.devices[2].data.neighbours)",
        json={"value": [1, 3]},
    )
    aioclient_mock.get(f"{run}/zway.devices[2].data.lastReceived.updateTime", json=5)
    assert await client.zway_neighbours(2) == [1, 3]
    assert await client.zway_last_received(2) == 5.0
    aioclient_mock.get(
        f"{run}/JSON.stringify(zway.devices[3].data.neighbours)", text="no json"
    )
    aioclient_mock.get(
        f"{run}/zway.devices[3].data.lastReceived.updateTime", text="no json"
    )
    assert await client.zway_neighbours(3) == []
    assert await client.zway_last_received(3) is None


async def test_session_is_renewed_once(
    client: EasytronClient, station: FakeStation
) -> None:
    await client.room_list()
    await client.room_list()
    assert station.sessions == 1
    station.reject_sessions = True
    with pytest.raises(EasytronAuthError):
        await client.room_list()
    assert station.sessions == 2


async def test_other_devices_are_not_a_station(
    client: EasytronClient, station: FakeStation
) -> None:
    station.serial = None
    assert await client.identify() == "[0a1b2c]"
    station.ping = lambda _: {}
    with pytest.raises(EasytronApiError):
        await client.identify()


async def test_login_errors(client: EasytronClient, station: FakeStation) -> None:
    station.user_token_response = lambda _: {
        "devicetoken_encrypted": "AAAA",
        "userid": 1,
    }
    with pytest.raises(EasytronAuthError):
        await client.login()
    station.broken.add("user_token_challenge")
    with pytest.raises(EasytronApiError):
        await client.login()


async def test_standby_request_format(
    client: EasytronClient, station: FakeStation
) -> None:
    await client.set_standby([1, 10])
    await client.set_standby([])
    assert station.writes == [
        (
            "scene_set",
            {"scene": "Standby", "active": "True", "duration": 1, "rooms": "[1,10]"},
        ),
        ("scene_set", {"scene": "Standby", "active": "False", "duration": 0}),
    ]
