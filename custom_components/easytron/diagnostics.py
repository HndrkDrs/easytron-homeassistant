"""Diagnostics support for EASYTRON."""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .api import EasytronApiError, EasytronAuthError
from .coordinator import EasytronConfigEntry

TO_REDACT = {
    CONF_HOST,
    CONF_PASSWORD,
    CONF_USERNAME,
    "mac",
    "remoteAddress",
    "servicecode",
    "sysinfo_macaddress",
    "sysinfo_serial_number",
    "title",
    "unique_id",
    "uniqueid",
    "zway_homeid",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: EasytronConfigEntry
) -> dict[str, Any]:
    """Return the raw answers of the base station without personal data."""
    coordinator = entry.runtime_data
    client = coordinator.client

    async def read(call: Awaitable[dict[str, Any]]) -> dict[str, Any]:
        try:
            return async_redact_data(await call, TO_REDACT)
        except (EasytronApiError, EasytronAuthError) as err:
            return {"error": type(err).__name__}

    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "dbmodules": await read(client.dbmodules()),
        "allmodules": await read(client.allmodules()),
        "room_list": await read(client.room_list()),
        "scene_status": await read(client.scene_status()),
        "version": await read(client.version()),
        "systemstate": await read(client.systemstate()),
        "schedules": {
            room.id: room.schedule for room in coordinator.data.rooms.values()
        },
        "flow": coordinator.flow_observer.learner.as_dict()
        if coordinator.flow_observer
        else None,
        "counts": {
            "devices": len(coordinator.data.devices),
            "rooms": len(coordinator.data.rooms),
            "mesh_nodes": len(coordinator.data.mesh),
        },
    }
