"""Button platform for EASYTRON."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import (
    ButtonDeviceClass,
    ButtonEntity,
    ButtonEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import EasytronClient
from .coordinator import EasytronConfigEntry
from .entity import EasytronSystemEntity

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class EasytronButtonDescription(ButtonEntityDescription):
    """Describes a button of the base station."""

    press_fn: Callable[[EasytronClient], Awaitable[dict[str, Any]]]


# Everything that changes the radio network has to be enabled by the user first.
BUTTONS = (
    EasytronButtonDescription(
        key="reboot",
        device_class=ButtonDeviceClass.RESTART,
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client: client.reboot(),
    ),
    EasytronButtonDescription(
        key="reorganize",
        translation_key="reorganize",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        press_fn=lambda client: client.reorganize(),
    ),
    EasytronButtonDescription(
        key="start_inclusion",
        translation_key="start_inclusion",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        press_fn=lambda client: client.start_inclusion(),
    ),
    EasytronButtonDescription(
        key="start_exclusion",
        translation_key="start_exclusion",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        press_fn=lambda client: client.start_exclusion(),
    ),
    EasytronButtonDescription(
        key="stop_learnmode",
        translation_key="stop_learnmode",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        press_fn=lambda client: client.stop_learnmode(),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EasytronConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    async_add_entities(
        EasytronButton(entry.runtime_data, description) for description in BUTTONS
    )


class EasytronButton(EasytronSystemEntity, ButtonEntity):
    """Triggers something on the base station."""

    entity_description: EasytronButtonDescription

    def __init__(self, coordinator, description) -> None:
        """Initialize the button."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        """Send the request."""
        await self.coordinator.async_request(
            self.entity_description.press_fn(self.coordinator.client)
        )
