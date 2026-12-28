"""Test that the dashboard card is offered."""

from unittest.mock import AsyncMock, Mock, patch

from custom_components.easytron import card
from custom_components.easytron.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component


async def test_card_is_loaded(hass: HomeAssistant) -> None:
    hass.config.components.add("frontend")
    hass.http = Mock(async_register_static_paths=AsyncMock())
    with patch.object(card, "add_extra_js_url") as add_url:
        assert await async_setup_component(hass, DOMAIN, {})
    [[[path]], _] = hass.http.async_register_static_paths.call_args
    assert card.CARD_FILE.is_file()
    assert path.path == str(card.CARD_FILE)
    [_, url] = add_url.call_args.args
    assert url.startswith(f"{path.url_path}?v=0.")


async def test_without_frontend(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
