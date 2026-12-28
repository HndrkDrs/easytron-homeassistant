"""Offer the dashboard card for editing schedules."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.frontend import (
    DOMAIN as FRONTEND_DOMAIN,
    add_extra_js_url,
)
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN

CARD_URL = f"/{DOMAIN}/schedule-card.js"
CARD_FILE = Path(__file__).parent / "www" / "schedule-card.js"


async def async_register_card(hass: HomeAssistant) -> None:
    """Load the card on all dashboards."""
    if FRONTEND_DOMAIN not in hass.config.components:
        return
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(CARD_FILE))]
    )
    # The version makes browsers fetch the file again after an update.
    integration = await async_get_integration(hass, DOMAIN)
    add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}")
