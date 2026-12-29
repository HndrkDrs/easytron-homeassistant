"""EASYTRON Stiebel Eltron heatapp integration."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import EasytronApiError, EasytronAuthError, EasytronClient
from .card import async_register_card
from .const import CONF_OBSERVE_FLOW, DOMAIN
from .coordinator import EasytronConfigEntry, EasytronCoordinator
from .entity import hub_device_details
from .flow_observer import FlowObserver, flow_store
from .services import async_setup_services

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.TIME,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions, so automations using them can always be checked."""
    async_setup_services(hass)
    await async_register_card(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: EasytronConfigEntry) -> bool:
    """Set up EASYTRON from a config entry."""
    client = EasytronClient(
        host=entry.data[CONF_HOST],
        username=entry.data[CONF_USERNAME],
        password=entry.data[CONF_PASSWORD],
        session=async_get_clientsession(hass),
    )
    try:
        hub_id = await client.identify()
        await client.login()
    except EasytronAuthError as err:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="auth_failed"
        ) from err
    except EasytronApiError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="request_failed",
            translation_placeholders={"error": str(err)},
        ) from err

    _async_use_hub_id(hass, entry, client.host, hub_id)

    coordinator = EasytronCoordinator(hass, entry, client, hub_id)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # Rooms and devices refer to the base station, so it has to exist first.
    hub_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, **hub_device_details(coordinator)
    )
    coordinator.hub_device_id = hub_device.id
    if entry.options.get(CONF_OBSERVE_FLOW):
        observer = FlowObserver(hass, coordinator, entry.options)
        await observer.async_load()
        coordinator.flow_observer = observer
        observer.async_update()
        # Added before the entities, so they always show the latest result.
        entry.async_on_unload(coordinator.async_add_listener(observer.async_update))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EasytronConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        ir.async_delete_issue(hass, DOMAIN, entry.runtime_data.silent_devices_issue_id)
        if observer := entry.runtime_data.flow_observer:
            await observer.async_save()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: EasytronConfigEntry) -> None:
    """Delete what was learned."""
    await flow_store(hass, entry).async_remove()


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: EasytronConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Allow deleting devices the base station does not know any more."""
    coordinator = entry.runtime_data
    current = coordinator.current_identifiers(coordinator.data)
    return not any(
        domain == DOMAIN and identifier in current
        for domain, identifier in device.identifiers
    )


@callback
def _async_use_hub_id(
    hass: HomeAssistant, entry: EasytronConfigEntry, host: str, hub_id: str
) -> None:
    """Make sure IDs are based on the serial number of the base station.

    Versions before 0.3.0 used the host, so a new IP address broke everything.
    """
    old_id = entry.unique_id
    if old_id != hub_id:
        if old_id and old_id != host and not old_id.startswith("["):
            raise ConfigEntryError(
                translation_domain=DOMAIN,
                translation_key="wrong_device",
                translation_placeholders={"host": host},
            )
        hass.config_entries.async_update_entry(entry, unique_id=hub_id)

    entity_registry = er.async_get(hass)
    prefix = f"easytron_{host}_"
    for entity in er.async_entries_for_config_entry(entity_registry, entry.entry_id):
        if entity.unique_id.startswith(prefix):
            entity_registry.async_update_entity(
                entity.entity_id,
                new_unique_id=f"{hub_id}_{entity.unique_id.removeprefix(prefix)}",
            )

    device_registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id):
        identifiers = {
            (domain, _new_identifier(identifier, host, hub_id))
            for domain, identifier in device.identifiers
        }
        if identifiers != device.identifiers:
            device_registry.async_update_device(device.id, new_identifiers=identifiers)


def _new_identifier(identifier: str, host: str, hub_id: str) -> str:
    if identifier == f"system_{host}":
        return hub_id
    if identifier.startswith(f"{host}_"):
        return f"{hub_id}_{identifier.removeprefix(f'{host}_')}"
    return identifier
