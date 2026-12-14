"""Diagnostics of the Presence & Arrival integration, with every secret and personal field redacted."""

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .coordinator import PresenceArrivalConfigEntry

# Keys whose values never leave the home: addresses, serial numbers, credentials.
TO_REDACT = {
    CONF_HOST,
    "device_id",
    "port",
    "latitude",
    "longitude",
    "controller_id",
    "site",
    "api_key",
    "api_secret",
    "client_id",
    "client_secret",
    "google_api_key",
    "here_api_key",
    "fingerprint",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: PresenceArrivalConfigEntry
) -> dict[str, Any]:
    """The entry's data and the device's last status, redacted."""
    return {
        "entry_data": async_redact_data(entry.data, TO_REDACT),
        "status": async_redact_data(asdict(entry.runtime_data.data), TO_REDACT),
    }
