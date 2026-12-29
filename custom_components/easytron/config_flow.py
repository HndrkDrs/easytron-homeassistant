"""Config flow for EASYTRON."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import probatio as vol

from homeassistant.components.binary_sensor import DOMAIN as BINARY_SENSOR_DOMAIN
from homeassistant.components.input_number import DOMAIN as INPUT_NUMBER_DOMAIN
from homeassistant.components.number import DOMAIN as NUMBER_DOMAIN
from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN, SensorDeviceClass
from homeassistant.config_entries import (
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_USERNAME,
    UnitOfTemperature,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .api import EasytronApiError, EasytronAuthError, EasytronClient
from .const import (
    CONF_CURVE_SLOPE,
    CONF_EXCLUDED_ROOMS,
    CONF_FLOW_TARGET,
    CONF_FLOW_TEMPERATURE,
    CONF_HEATING,
    CONF_OBSERVE_FLOW,
    CONF_OUTDOOR,
    CONF_ROOM_SETPOINT,
    CONF_TOLERANCE,
    DEFAULT_TOLERANCE,
    DEFAULT_USERNAME,
    DOMAIN,
)
from .coordinator import EasytronConfigEntry

_LOGGER = logging.getLogger(__name__)

LOGIN_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME, default=DEFAULT_USERNAME): str,
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)
FULL_SCHEMA = vol.Schema({vol.Required(CONF_HOST): str}).extend(LOGIN_SCHEMA.schema)

TEMPERATURE = EntitySelector(
    EntitySelectorConfig(
        domain=SENSOR_DOMAIN, device_class=SensorDeviceClass.TEMPERATURE
    )
)
SETTING = EntitySelector(
    EntitySelectorConfig(domain=[NUMBER_DOMAIN, INPUT_NUMBER_DOMAIN, SENSOR_DOMAIN])
)
OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_OBSERVE_FLOW, default=False): BooleanSelector(),
        vol.Optional(CONF_FLOW_TARGET): TEMPERATURE,
        vol.Optional(CONF_OUTDOOR): TEMPERATURE,
        vol.Optional(CONF_FLOW_TEMPERATURE): TEMPERATURE,
        vol.Optional(CONF_HEATING): EntitySelector(
            EntitySelectorConfig(domain=BINARY_SENSOR_DOMAIN)
        ),
        vol.Optional(CONF_CURVE_SLOPE): SETTING,
        vol.Optional(CONF_ROOM_SETPOINT): SETTING,
        vol.Required(CONF_TOLERANCE, default=DEFAULT_TOLERANCE): NumberSelector(
            NumberSelectorConfig(
                min=0.2,
                max=2,
                step=0.1,
                unit_of_measurement=UnitOfTemperature.KELVIN,
            )
        ),
    }
)


class EasytronConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for EASYTRON."""

    VERSION = 1

    _host: str

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: EasytronConfigEntry,
    ) -> EasytronOptionsFlow:
        """Return the flow for the options."""
        return EasytronOptionsFlow()

    async def _async_check(
        self, data: Mapping[str, Any]
    ) -> tuple[str | None, dict[str, str]]:
        """Log in and return the ID of the base station or the errors to show."""
        client = EasytronClient(
            host=data[CONF_HOST],
            username=data[CONF_USERNAME],
            password=data[CONF_PASSWORD],
            session=async_get_clientsession(self.hass),
        )
        try:
            hub_id = await client.identify()
            await client.login()
        except EasytronAuthError:
            return None, {"base": "invalid_auth"}
        except EasytronApiError:
            return None, {"base": "cannot_connect"}
        except Exception:
            _LOGGER.exception("Unexpected error during EASYTRON setup")
            return None, {"base": "unknown"}
        return hub_id, {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle a setup started by the user."""
        errors: dict[str, str] = {}
        if user_input is not None:
            hub_id, errors = await self._async_check(user_input)
            if not errors:
                await self.async_set_unique_id(hub_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="EASYTRON", data=user_input)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(FULL_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_dhcp(
        self, discovery_info: DhcpServiceInfo
    ) -> ConfigFlowResult:
        """Handle a base station found in the network, or its new address."""
        self._host = discovery_info.ip
        client = EasytronClient(self._host, "", "", async_get_clientsession(self.hass))
        try:
            hub_id = await client.identify()
        except EasytronApiError:
            return self.async_abort(reason="cannot_connect")
        await self.async_set_unique_id(hub_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: self._host})
        self._async_abort_entries_match({CONF_HOST: self._host})
        self.context["title_placeholders"] = {"name": f"EASYTRON ({self._host})"}
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the login of a discovered base station."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {CONF_HOST: self._host, **user_input}
            _, errors = await self._async_check(data)
            if not errors:
                return self.async_create_entry(title="EASYTRON", data=data)
        return self.async_show_form(
            step_id="discovery_confirm",
            data_schema=self.add_suggested_values_to_schema(LOGIN_SCHEMA, user_input),
            description_placeholders={"host": self._host},
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle a rejected login."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new login."""
        entry = self._get_reauth_entry()
        return await self._async_update_entry_step(
            "reauth_confirm", LOGIN_SCHEMA, entry.data, user_input
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user change address and login."""
        entry = self._get_reconfigure_entry()
        return await self._async_update_entry_step(
            "reconfigure", FULL_SCHEMA, entry.data, user_input
        )

    async def _async_update_entry_step(
        self,
        step_id: str,
        schema: vol.Schema,
        current: Mapping[str, Any],
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """Check changed settings and store them for the same base station."""
        errors: dict[str, str] = {}
        if user_input is not None:
            hub_id, errors = await self._async_check({**current, **user_input})
            if not errors:
                await self.async_set_unique_id(hub_id)
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                entry = (
                    self._get_reauth_entry()
                    if step_id == "reauth_confirm"
                    else self._get_reconfigure_entry()
                )
                return self.async_update_reload_and_abort(
                    entry, data_updates=user_input
                )
        suggested = user_input or {
            key: value for key, value in current.items() if key != CONF_PASSWORD
        }
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            description_placeholders={"host": current[CONF_HOST]},
            errors=errors,
        )


class EasytronOptionsFlow(OptionsFlowWithReload):
    """Select what is needed to observe the flow temperature."""

    config_entry: EasytronConfigEntry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and check all options."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="not_loaded")
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input[CONF_OBSERVE_FLOW]:
                errors = {
                    key: "required"
                    for key in (CONF_FLOW_TARGET, CONF_OUTDOOR)
                    if not user_input.get(key)
                }
            if not errors:
                return self.async_create_entry(data=user_input)
        rooms = self.config_entry.runtime_data.data.rooms.values()
        schema = OPTIONS_SCHEMA.extend(
            {
                vol.Optional(CONF_EXCLUDED_ROOMS): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=str(room.id), label=room.name)
                            for room in rooms
                        ],
                        multiple=True,
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or self.config_entry.options
            ),
            errors=errors,
        )
