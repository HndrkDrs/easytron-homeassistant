"""Test the automation that installs new releases."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    async_mock_service,
)

from homeassistant.components import automation
from homeassistant.components.blueprint import models
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.setup import async_setup_component
from homeassistant.util import yaml as yaml_util

BLUEPRINT = (
    Path(__file__).parents[1] / "blueprints/automation/easytron/auto_update.yaml"
)
FEED, UPDATE = "event.easytron_releases", "update.easytron_update"
RELEASES = "https://github.com/HndrkDrs/easytron-homeassistant/releases/tag/"


class System:
    """Stands in for GitHub, the Marketplace and Home Assistant itself."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.installation_works = True
        self.installed("v0.3.0")
        self.refreshes = async_mock_service(hass, "homeassistant", "update_entity")
        self.restarts = async_mock_service(hass, "homeassistant", "restart")
        self.messages = async_mock_service(hass, "persistent_notification", "create")
        self.updates: list[ServiceCall] = []
        hass.services.async_register("update", "install", self.install)

    def installed(self, version: str | None) -> None:
        attributes = {"installed_version": version, "friendly_name": "EASYTRON"}
        self.hass.states.async_set(UPDATE, "off", attributes)

    async def install(self, call: ServiceCall) -> None:
        self.updates.append(call)
        if self.installation_works:
            self.installed(call.data["version"])

    async def release(self, version: str) -> None:
        self.hass.states.async_set(FEED, version, {"link": RELEASES + version})
        await self.hass.async_block_till_done()


@pytest.fixture
async def setup(hass: HomeAssistant) -> AsyncGenerator[Callable]:
    async def create(**inputs: bool) -> System:
        system = System(hass)
        await system.release("v0.3.0")
        blueprint = models.Blueprint(
            yaml_util.load_yaml(BLUEPRINT),
            expected_domain="automation",
            path=BLUEPRINT.name,
            schema=automation.config.AUTOMATION_BLUEPRINT_SCHEMA,
        )
        config = {
            "alias": "Update",
            "use_blueprint": {
                "path": BLUEPRINT.name,
                "input": {"feed": FEED, "update": UPDATE, **inputs},
            },
        }
        with patch.object(
            models.DomainBlueprints, "_load_blueprint", return_value=blueprint
        ):
            assert await async_setup_component(
                hass, "automation", {"automation": config}
            )
            await hass.async_block_till_done()
        assert hass.states.get("automation.update").state == "on"
        return system

    yield create
    await hass.services.async_call(
        "automation", "turn_off", {"entity_id": "automation.update"}, blocking=True
    )


async def test_new_release_is_installed(hass: HomeAssistant, setup: Callable) -> None:
    system = await setup()
    await system.release("v0.10.0")  # newer than 0.9 although it sorts before it
    assert len(system.updates) == 1
    assert system.updates[0].data["entity_id"] in (UPDATE, [UPDATE])
    assert system.updates[0].data["version"] == "v0.10.0"
    assert len(system.restarts) == 1
    await system.release("v0.10.0")
    await hass.async_block_till_done()
    assert len(system.restarts) == 1


@pytest.mark.parametrize("version", ["v0.3.0", "v0.2.9", "v0.4.0-beta.1", "main", ""])
async def test_other_releases_are_ignored(setup: Callable, version: str) -> None:
    system = await setup()
    await system.release(version)
    assert not system.updates
    assert not system.restarts


@pytest.mark.parametrize("version", [None, "f183d86"])
async def test_unknown_installed_version(setup: Callable, version: str | None) -> None:
    system = await setup()
    system.installed(version)
    await system.release("v0.4.0")
    assert not system.updates


async def test_feed_is_polled(hass: HomeAssistant, setup: Callable, freezer) -> None:
    system = await setup()
    system.installed("v0.2.0")
    freezer.move_to("2026-12-24T09:10:00+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert system.refreshes[0].data["entity_id"] in (FEED, [FEED])
    assert system.updates[0].data["version"] == "v0.3.0"
    assert len(system.restarts) == 1


async def test_no_restart_after_failed_installation(
    hass: HomeAssistant, setup: Callable, freezer
) -> None:
    system = await setup()
    system.installation_works = False
    hass.states.async_set(FEED, "new", {"link": f"{RELEASES}v0.4.0"})
    while not system.updates:
        await asyncio.sleep(0)
    assert not system.messages
    freezer.tick(61)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(system.updates) == 1
    assert not system.restarts
    assert "was not installed" in system.messages[0].data["message"]


async def test_restart_can_be_switched_off(setup: Callable) -> None:
    system = await setup(restart=False)
    await system.release("v0.4.0")
    assert len(system.updates) == 1
    assert not system.restarts
    assert "after a restart" in system.messages[0].data["message"]


def test_offers_marketplace_and_hacs_entities() -> None:
    inputs = yaml_util.load_yaml(BLUEPRINT)["blueprint"]["input"]
    filters = inputs["update"]["selector"]["entity"]["filter"]
    assert {item["integration"] for item in filters} == {"marketplace", "hacs"}
    assert {item["domain"] for item in filters} == {"update"}
