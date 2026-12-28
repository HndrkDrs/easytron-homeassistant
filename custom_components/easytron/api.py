"""Async client for the local HTTP API of the EASYTRON heatapp base station.

Login: the base station sends a challenge token, the client answers with
md5(password + challenge) and receives a session token, encrypted with
AES-256-CBC using SHA256(password) as key and a fixed IV.

Every other request carries request_signature: md5 over the sorted parameters
as "k=v|k=v|" followed by the session token.

AES_IV, PRODUCT and UDID are the values used by the station's own web page.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
from typing import Any
from urllib.parse import quote

import aiohttp
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.padding import PKCS7

_LOGGER = logging.getLogger(__name__)

AES_IV = base64.b64decode("D3GC5NQEFH13is04KD2tOg==")
PRODUCT = "stiebel-eltron"
UDID = "web"


class EasytronAuthError(Exception):
    """The base station rejected the login or the session."""


class EasytronApiError(Exception):
    """The base station cannot be reached or gave no usable answer."""


class EasytronClient:
    """Async client for the heatapp HTTP API."""

    def __init__(
        self,
        host: str,
        username: str,
        password: str,
        session: aiohttp.ClientSession,
    ) -> None:
        base = host.strip().rstrip("/")
        if not base.startswith("http"):
            base = "http://" + base
        self._base = base
        self._host = base.replace("http://", "").replace("https://", "").split(":")[0]
        self._username = username
        self._password = password
        self._session = session
        self._devicetoken: str | None = None
        self._userid: int | None = None
        self._reqcount = 0
        self._lock = asyncio.Lock()

    @property
    def host(self) -> str:
        """Address without scheme and port."""
        return self._host

    # ------------------------------------------------------------------
    # Low level HTTP
    # ------------------------------------------------------------------
    async def _post(
        self,
        path: str,
        data: dict[str, Any],
        timeout: int = 30,
    ) -> str:
        """POST form-encoded data, returning text body.

        Lists are encoded as repeated key[] params to match jQuery default.
        """
        # Flatten list values into key[]=v pairs (ordered list of tuples).
        form: list[tuple[str, str]] = []
        for k, v in data.items():
            if isinstance(v, list):
                for item in v:
                    form.append((f"{k}[]", str(item)))
            elif v is None:
                continue
            else:
                form.append((k, str(v)))

        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Requested-With": "XMLHttpRequest",
        }
        url = self._base + path
        try:
            async with self._session.post(
                url,
                data=form,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                return await resp.text(errors="replace")
        except TimeoutError as err:
            raise EasytronApiError(f"Timeout posting {path}") from err
        except aiohttp.ClientError as err:
            raise EasytronApiError(f"HTTP error posting {path}: {err}") from err

    async def _post_json(
        self,
        path: str,
        data: dict[str, Any],
        timeout: int = 30,
    ) -> dict[str, Any]:
        text = await self._post(path, data, timeout=timeout)
        try:
            result = json.loads(text)
        except json.JSONDecodeError as err:
            raise EasytronApiError(f"No JSON answer from {path}") from err
        if not isinstance(result, dict):
            raise EasytronApiError(f"Unexpected answer from {path}")
        return result

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------
    async def login(self) -> None:
        """Perform full challenge/response login."""
        ch = await self._post_json(
            "/api/user/token/challenge",
            {"udid": UDID, "product": PRODUCT},
        )
        if not ch.get("success") or "devicetoken" not in ch:
            raise EasytronApiError(f"No login challenge: {ch.get('message')}")
        challenge_token = ch["devicetoken"]

        hashed = hashlib.md5((self._password + challenge_token).encode()).hexdigest()
        lg = await self._post_json(
            "/api/user/token/response",
            {
                "udid": UDID,
                "product": PRODUCT,
                "login": self._username,
                "devicename": "HomeAssistant",
                "token": challenge_token,
                "hashed": hashed,
            },
        )
        if not lg.get("success") or "devicetoken_encrypted" not in lg:
            raise EasytronAuthError(lg.get("message") or "login rejected")

        try:
            self._devicetoken = self._decrypt(lg["devicetoken_encrypted"])
        except ValueError as err:
            raise EasytronAuthError("session token cannot be decrypted") from err
        self._userid = lg["userid"]
        self._reqcount = 0
        _LOGGER.debug("EASYTRON login success userid=%s", self._userid)

    def _decrypt(self, token: str) -> str:
        key = hashlib.sha256(self._password.encode()).digest()
        decryptor = Cipher(algorithms.AES(key), modes.CBC(AES_IV)).decryptor()
        unpadder = PKCS7(algorithms.AES.block_size).unpadder()
        padded = decryptor.update(base64.b64decode(token)) + decryptor.finalize()
        return (unpadder.update(padded) + unpadder.finalize()).decode()

    async def identify(self) -> str:
        """Return a stable ID of the base station. Works without login."""
        version = await self.version()
        if serial := version.get("sysinfo_serial_number"):
            return str(serial)
        if unique_id := (await self.ping()).get("uniqueid"):
            return str(unique_id)
        raise EasytronApiError("This is not a heatapp base station")

    # ------------------------------------------------------------------
    # Signing
    # ------------------------------------------------------------------
    @staticmethod
    def _sign(devicetoken: str, params: dict[str, Any]) -> str:
        parts: list[str] = []
        for k in sorted(params.keys()):
            v = params[k]
            if isinstance(v, list):
                if len(v) >= 2:
                    parts.append(f"{k}=[{','.join(map(str, v))}]")
                else:
                    parts.append(f"{k}={v[0]}")
            elif v is None:
                continue
            else:
                parts.append(f"{k}={v}")
        sigstr = "|".join(parts) + "|"
        return hashlib.md5((sigstr + devicetoken).encode()).hexdigest()

    # ------------------------------------------------------------------
    # Signed call
    # ------------------------------------------------------------------
    async def call(
        self,
        path: str,
        extra: dict[str, Any] | None = None,
        timeout: int = 30,
        _retry: bool = True,
    ) -> dict[str, Any]:
        """Make a signed POST. Auto re-login on session expiry."""
        async with self._lock:
            if not self._devicetoken:
                await self.login()
            token = self._devicetoken
            self._reqcount += 1
            params: dict[str, Any] = dict(extra or {})
            params["product"] = PRODUCT
            params["udid"] = UDID
            params["reqcount"] = self._reqcount
            params["userid"] = self._userid
            params["request_signature"] = self._sign(
                self._devicetoken,  # type: ignore[arg-type]
                {k: v for k, v in params.items() if k != "request_signature"},
            )
            data = await self._post_json(path, params, timeout=timeout)

        if data.get("loginRejected"):
            if not _retry:
                raise EasytronAuthError(f"No permission for {path}")
            _LOGGER.debug("Session rejected, logging in again")
            if self._devicetoken == token:
                self._devicetoken = None
            return await self.call(path, extra, timeout=timeout, _retry=False)
        return data

    # ------------------------------------------------------------------
    # Convenience wrappers for documented endpoints
    # ------------------------------------------------------------------
    async def ping(self) -> dict[str, Any]:
        return await self._post_json("/api/ping", {"udid": UDID, "product": PRODUCT})

    async def version(self) -> dict[str, Any]:
        return await self._post_json("/api/version", {"udid": UDID, "product": PRODUCT})

    async def dbmodules(self) -> dict[str, Any]:
        return await self.call("/shared-gw/api/gateway/dbmodules")

    async def allmodules(self) -> dict[str, Any]:
        return await self.call("/shared-gw/api/gateway/allmodules")

    async def systemstate(self) -> dict[str, Any]:
        return await self.call("/api/systemstate")

    async def datetime_get(self) -> dict[str, Any]:
        return await self.call("/admin/datetime/get")

    async def systeminformation_get(self) -> dict[str, Any]:
        return await self.call("/admin/systeminformation/get")

    async def start_inclusion(self) -> dict[str, Any]:
        return await self.call(
            "/shared-gw/api/room/setlearnmode",
            {"status": 1, "remove_device": "false"},
        )

    async def start_exclusion(self) -> dict[str, Any]:
        return await self.call(
            "/shared-gw/api/room/setlearnmode",
            {"status": 1, "remove_device": "true"},
        )

    async def stop_learnmode(self) -> dict[str, Any]:
        return await self.call(
            "/shared-gw/api/room/setlearnmode",
            {"status": 0, "remove_device": "false"},
        )

    async def remove_device(self, device_id: str) -> dict[str, Any]:
        """SAFE remove (DB only, no radio action)."""
        return await self.call("/shared-gw/api/gateway/removedevice", {"id": device_id})

    async def room_list(self) -> dict[str, Any]:
        return await self.call("/api/room/list")

    async def set_temperature(
        self, room_id: int, temperature: float, change_mode: int = 0
    ) -> dict[str, Any]:
        """Set the current target (0), night (1) or day (2) temperature."""
        params: dict[str, Any] = {"roomid": room_id, "temperature": temperature}
        if change_mode:
            params["change_mode"] = change_mode
        return await self.call("/api/room/settemperature", params)

    async def scene_status(self) -> dict[str, Any]:
        return await self.call("/api/scene/status")

    async def set_standby(self, room_ids: list[int]) -> dict[str, Any]:
        """Start standby for these rooms, or end it for all if there are none."""
        params: dict[str, Any] = {"scene": "Standby", "active": "False", "duration": 0}
        if room_ids:
            params.update(
                active="True",
                duration=1,
                rooms=f"[{','.join(str(rid) for rid in room_ids)}]",
            )
        return await self.call("/api/scene/set", params)

    # Without the "2" the times are decimal hours, and the base station keeps
    # only one decimal: 23:20 would become 23:18.
    async def get_switchingtimes(self, room_id: int, room_name: str) -> dict[str, Any]:
        return await self.call(
            "/api/room/switchingtimes/get2",
            {"roomid": room_id, "roomname": room_name},
        )

    async def set_switchingtimes(
        self, room_id: int, room_name: str, times: dict[str, str]
    ) -> dict[str, Any]:
        """Replace the whole week with "from", "to" and "type"."""
        return await self.call(
            "/api/room/switchingtimes/set2",
            {"roomid": room_id, "roomname": room_name, **times},
        )

    async def reorganize(self) -> dict[str, Any]:
        return await self.call("/shared-gw/api/gateway/reorganize")

    async def reboot(self) -> dict[str, Any]:
        return await self.call("/common/admin/system/reboot")

    # ------------------------------------------------------------------
    # Z-Way direct API (port 8083, read-only)
    # ------------------------------------------------------------------
    async def zway_get(self, expr: str, timeout: int = 10) -> Any:
        """GET from /ZWaveAPI/Run/<expr> on port 8083.

        Only use for reads — writes desync the heatapp daemon.
        """
        url = f"http://{self._host}:8083/ZWaveAPI/Run/{quote(expr, safe='.()[]=')}"
        try:
            async with self._session.get(
                url, timeout=aiohttp.ClientTimeout(total=timeout)
            ) as resp:
                return json.loads(await resp.text())
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            _LOGGER.debug("zway_get failed: %s", err)
            return None

    async def zway_neighbours(self, node_id: int) -> list[int]:
        """Return the neighbours list for a node id (may be empty).

        The neighbours field has type "binary" in Z-Way, so querying
        .value directly returns raw bytes that JSON cannot decode.
        We wrap with JSON.stringify() to get the decoded object and
        then read .value from the parsed result.
        """
        res = await self.zway_get(
            f"JSON.stringify(zway.devices[{node_id}].data.neighbours)"
        )
        if isinstance(res, dict):
            val = res.get("value")
            if isinstance(val, list):
                return [int(x) for x in val if isinstance(x, (int, float))]
        return []

    async def zway_last_received(self, node_id: int) -> float | None:
        res = await self.zway_get(
            f"zway.devices[{node_id}].data.lastReceived.updateTime"
        )
        if isinstance(res, (int, float)):
            return float(res)
        return None
