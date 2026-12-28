"""A simulated base station with made-up rooms, using the real data format."""

from __future__ import annotations

import base64
from collections.abc import Generator
import hashlib
import json
from typing import Any
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.padding import PKCS7
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.easytron.api import AES_IV, EasytronApiError, EasytronClient
from custom_components.easytron.const import DOMAIN, UPDATE_INTERVAL
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

HOST = "192.0.2.1"
SERIAL = "123456789012"
LOGIN = {CONF_USERNAME: "Expert", CONF_PASSWORD: "secret"}
ENTRY_DATA = {CONF_HOST: HOST, **LOGIN}
DAY = 86400


def week(*slots: tuple[str, str], kind: str = "H") -> list[dict | None]:
    """Return the same slots for every weekday."""
    day = [{"from": a, "to": b, "type": kind} for a, b in slots]
    return (day + [None] * (3 - len(day))) * 7


class FakeStation:
    """Answers like the base station and stores what is written."""

    def __init__(self) -> None:
        self.password = "secret"
        self.serial: str | None = SERIAL
        self.offline = False
        self.reject_sessions = False
        self.reject_writes = False
        self.ignore_standby_rooms = False
        self.ignore_schedule = False
        self.broken: set[str] = set()
        self.standby = False
        self.sessions = 0
        self.writes: list[tuple[str, dict[str, Any]]] = []
        self.modules = {
            "a": self.module("Radiator", "Living", 2, battery=51),
            "b": self.module("Sensor", "Living", 3, type="sensor", battery=0),
            "c": self.module("Floor", "Office", 4, type="floor"),
            "d": self.module("Range", "", 5, type="repeater_bare"),
        }
        self.ages = {"a": 60, "b": 60, "c": 60, "d": 60}
        self.rooms = {1: self.room(1, "Living"), 2: self.room(2, "Office")}
        self.room_devices = {1: ["a", "b"], 2: ["c"]}
        self.schedules = {
            1: week(("06:00", "14:00")),
            2: week(("06:00", "14:00")),
        }

    @staticmethod
    def module(name: str, room: str, node: int, **extra: Any) -> dict[str, Any]:
        return {
            "name": name,
            "room": room,
            "nodeid": str(node),
            "type": "thermostat",
            "currentTemperature": 20.5,
            "desiredTemperature": 21,
            "isFailed": False,
            "interviewDone": True,
            **extra,
        }

    @staticmethod
    def room(room_id: int, name: str) -> dict[str, Any]:
        return {
            "id": room_id,
            "name": name,
            "originalName": f"Old {name}",
            "desiredTemperature": 21,
            "roomstatus": 121,
            "desiredTempDay": 21,
            "desiredTempNight": 18,
            "minTemperature": 18,
            "maxTemperature": 28,
            "actualTemperature": 20.5,
            "isComfortMode": False,
            "scheduleTempMin": 16,
            "scheduleTempMax": 28,
        }

    # -- requests ----------------------------------------------------------
    def post(self, path: str, data: dict[str, Any]) -> str:
        if self.offline:
            raise EasytronApiError("offline")
        name = path.rsplit("/api/", 1)[-1].strip("/").replace("/", "_")
        if name in self.broken:
            return json.dumps({"success": False, "message": "broken"})
        if "request_signature" in data and self.reject_sessions:
            return json.dumps({"success": False, "loginRejected": True})
        return json.dumps({"success": True, **getattr(self, name)(data)})

    def write(self, name: str, data: dict[str, Any]) -> dict[str, Any]:
        internal = {"product", "udid", "reqcount", "userid", "request_signature"}
        self.writes.append((name, {k: v for k, v in data.items() if k not in internal}))
        return {"success": False, "message": "nope"} if self.reject_writes else {}

    def version(self, _: Any) -> dict[str, Any]:
        serial = {"sysinfo_serial_number": self.serial} if self.serial else {}
        return {**serial, "server": "2.2", "zway_homeid": "home", "servicecode": "x"}

    def ping(self, _: Any) -> dict[str, Any]:
        return {"uniqueid": "[0a1b2c]", "remoteAddress": "192.0.2.9"}

    def user_token_challenge(self, _: Any) -> dict[str, Any]:
        return {"devicetoken": "challenge"}

    def user_token_response(self, data: dict[str, Any]) -> dict[str, Any]:
        expected = hashlib.md5(f"{self.password}challenge".encode()).hexdigest()
        if data["hashed"] != expected:
            return {"success": False, "message": "wrong password"}
        self.sessions += 1
        padder = PKCS7(128).padder()
        key = hashlib.sha256(self.password.encode()).digest()
        encryptor = Cipher(algorithms.AES(key), modes.CBC(AES_IV)).encryptor()
        padded = padder.update(b"session") + padder.finalize()
        token = base64.b64encode(encryptor.update(padded) + encryptor.finalize())
        return {"devicetoken_encrypted": token.decode(), "userid": 7}

    def gateway_dbmodules(self, _: Any) -> dict[str, Any]:
        now = dt_util.utcnow().timestamp()
        return {
            "controllerState": 0,
            "reorganization": {"running": False, "startTime": int(now - DAY) * 1000},
            "modules": {
                key: {"lastResponse": int(now - self.ages[key]) * 1000, **module}
                for key, module in self.modules.items()
            },
        }

    def gateway_allmodules(self, _: Any) -> dict[str, Any]:
        return {
            "modules": {
                "rooms": {
                    str(rid): {
                        "name": room["name"],
                        "minTemperature": 18,
                        "maxTemperature": 28,
                        "modules": {key: {} for key in self.room_devices[rid]},
                    }
                    for rid, room in self.rooms.items()
                }
            }
        }

    def room_list(self, _: Any) -> dict[str, Any]:
        return {"groups": [{"rooms": list(self.rooms.values())}]}

    def room_settemperature(self, data: dict[str, Any]) -> dict[str, Any]:
        result = self.write("temperature", data)
        if not self.reject_writes:
            field = ("desiredTemperature", "desiredTempNight", "desiredTempDay")
            room = self.rooms[int(data["roomid"])]
            room[field[int(data.get("change_mode", 0))]] = float(data["temperature"])
        return result

    def scene_status(self, _: Any) -> dict[str, Any]:
        return {"isStandby": self.standby}

    def scene_set(self, data: dict[str, Any]) -> dict[str, Any]:
        result = self.write("scene_set", data)
        if self.reject_writes:
            return result
        self.standby = data["active"] == "True"
        wanted = json.loads(data.get("rooms", "[]"))
        for rid, room in self.rooms.items():
            on = self.standby and (self.ignore_standby_rooms or rid in wanted)
            room["desiredTemperature"] = 16 if on else 21
            if room["roomstatus"] != 99:
                room["roomstatus"] = 132 if on else 121
        return result

    def room_switchingtimes_get2(self, data: dict[str, Any]) -> dict[str, Any]:
        room = self.rooms[int(data["roomid"])]
        if data["roomname"] != room.get("originalName"):
            return {"success": False, "message": "wrong name"}
        return {"switchingtimes": self.schedules[room["id"]]}

    def room_switchingtimes_set2(self, data: dict[str, Any]) -> dict[str, Any]:
        result = self.write("schedule", data)
        if not (self.ignore_schedule or self.reject_writes):
            columns = [data[key].split(",") for key in ("from", "to", "type")]
            self.schedules[int(data["roomid"])] = [
                {"from": start, "to": end.rjust(5, "0"), "type": kind}
                if start
                else None
                for start, end, kind in zip(*columns, strict=True)
            ]
        return result

    def __getattr__(self, name: str) -> Any:
        """Accept everything else as an action without effect."""
        if name.startswith("__"):
            raise AttributeError(name)
        reads = ("systemstate", "datetime", "systeminformation")
        if any(part in name for part in reads):
            return lambda _: {}
        return lambda data: self.write(name, data)


@pytest.fixture
def station() -> Generator[FakeStation]:
    """Replace the network by a simulated base station."""
    fake = FakeStation()

    async def post(_: Any, path: str, data: dict[str, Any], timeout: int = 30) -> str:
        return fake.post(path, data)

    async def zway(_: Any, expr: str, timeout: int = 10) -> Any:
        if fake.offline:
            return None
        if "neighbours" in expr:
            return {"value": [1, 3] if "[2]" in expr else [2]}
        return dt_util.utcnow().timestamp() - 30

    with (
        patch.object(EasytronClient, "_post", post),
        patch.object(EasytronClient, "zway_get", zway),
        patch("custom_components.easytron.coordinator.CHANGE_DELAY", 0),
    ):
        yield fake


@pytest.fixture(autouse=True)
async def environment(
    hass: HomeAssistant,
    enable_custom_integrations: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Use a fixed local time: Thursday, 10 o'clock."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to("2026-12-24T09:00:00+00:00")


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return a config entry that is not set up yet."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="EASYTRON", unique_id=SERIAL, data=ENTRY_DATA
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def loaded(
    hass: HomeAssistant, station: FakeStation, entry: MockConfigEntry
) -> MockConfigEntry:
    """Return a config entry that is set up."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
def entity_registry_enabled_by_default() -> Generator[None]:
    """Load entities that are disabled by default."""
    with patch(
        "homeassistant.helpers.entity.Entity.entity_registry_enabled_default", True
    ):
        yield


@pytest.fixture
def update(hass: HomeAssistant, freezer: FrozenDateTimeFactory):
    """Let the integration poll again."""

    async def poll(times: int = 1) -> None:
        for _ in range(times):
            freezer.tick(UPDATE_INTERVAL)
            async_fire_time_changed(hass)
            await hass.async_block_till_done(wait_background_tasks=True)

    return poll
