"""Actions of the EASYTRON integration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import probatio as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_CONFIG_ENTRY_ID, ATTR_DEVICE_ID, ATTR_TEMPERATURE
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import EasytronClient
from .const import DOMAIN
from .coordinator import EasytronConfigEntry, EasytronCoordinator

ATTR_ROOM_ID = "room_id"

SERVICE_SET_ROOM_TARGET_TEMPERATURE = "set_room_target_temperature"
SERVICE_REMOVE_DEVICE = "remove_device"

SCHEMA = vol.Schema({vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string})

# Actions that only trigger something on the base station
SIMPLE_ACTIONS: dict[str, Callable[[EasytronClient], Awaitable[dict[str, Any]]]] = {
    "network_heal": lambda client: client.reorganize(),
    "start_inclusion": lambda client: client.start_inclusion(),
    "start_exclusion": lambda client: client.start_exclusion(),
}


def _coordinator(call: ServiceCall) -> EasytronCoordinator:
    """Return the base station a call is meant for."""
    entries: list[EasytronConfigEntry] = [
        entry
        for entry in call.hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
        and call.data.get(ATTR_CONFIG_ENTRY_ID) in (None, entry.entry_id)
    ]
    if len(entries) != 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="several_stations" if entries else "not_loaded",
        )
    return entries[0].runtime_data


async def _trigger(call: ServiceCall) -> None:
    coordinator = _coordinator(call)
    await coordinator.async_request(SIMPLE_ACTIONS[call.service](coordinator.client))


async def _remove_device(call: ServiceCall) -> None:
    coordinator = _coordinator(call)
    await coordinator.async_request(
        coordinator.client.remove_device(call.data[ATTR_DEVICE_ID])
    )
    await coordinator.async_request_refresh()


async def _set_room_target_temperature(call: ServiceCall) -> None:
    coordinator = _coordinator(call)
    room_id = call.data[ATTR_ROOM_ID]
    if room_id not in coordinator.data.rooms:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_room",
            translation_placeholders={"room_id": str(room_id)},
        )
    await coordinator.async_set_room_temperature(room_id, call.data[ATTR_TEMPERATURE])


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    for name in SIMPLE_ACTIONS:
        hass.services.async_register(DOMAIN, name, _trigger, schema=SCHEMA)
    hass.services.async_register(
        DOMAIN,
        SERVICE_REMOVE_DEVICE,
        _remove_device,
        schema=SCHEMA.extend({vol.Required(ATTR_DEVICE_ID): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_ROOM_TARGET_TEMPERATURE,
        _set_room_target_temperature,
        schema=SCHEMA.extend(
            {
                vol.Required(ATTR_ROOM_ID): vol.Coerce(int),
                vol.Required(ATTR_TEMPERATURE): vol.Coerce(float),
            }
        ),
    )
