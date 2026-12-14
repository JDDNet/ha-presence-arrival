"""Config flow of the Presence & Arrival integration: asks for the device's host and checks it answers."""

from typing import Any, override

import probatio
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import PresenceArrivalClient, PresenceArrivalConnectionError
from .const import DOMAIN, LOGGER

STEP_USER_SCHEMA = probatio.Schema({probatio.Required(CONF_HOST): str})


class PresenceArrivalConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up one config entry per device."""

    VERSION = 1

    @override
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the host, read the device, and create its entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            client = PresenceArrivalClient(
                user_input[CONF_HOST], async_get_clientsession(self.hass)
            )
            try:
                status = await client.async_get_status()
            except PresenceArrivalConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:  # the one place a bare except is allowed: the flow's last clause
                LOGGER.exception("Unexpected error while reading the device")
                errors["base"] = "unknown"
            else:
                # The device's own ID, never the host: an address changes, the device does not.
                await self.async_set_unique_id(status.device_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=status.name, data={CONF_HOST: user_input[CONF_HOST]}
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(STEP_USER_SCHEMA, user_input),
            errors=errors,
        )
