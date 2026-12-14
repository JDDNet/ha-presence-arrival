"""Diagnostics of the Presence & Arrival integration, with every secret and personal field redacted.

Redacted: keys and secrets, controller addresses and IDs, MACs, hostnames, IPs,
every coordinate, and the Residents' names and their `person` and tracker entity
IDs (a Resident is "Resident 1", "Resident 2"). The engine's state is built here
from the facts that help debugging, never from a copy of the entities' attributes.
"""

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_LATITUDE, CONF_LONGITUDE, CONF_PORT
from homeassistant.core import HomeAssistant

from .const import (
    CONF_API_KEY,
    CONF_API_SECRET,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_CONTROLLER_ID,
    CONF_FINGERPRINT,
    CONF_GOOGLE_API_KEY,
    CONF_HERE_API_KEY,
    CONF_PERSON,
    CONF_PHONE_HOSTNAME,
    CONF_PHONE_MAC,
    CONF_SITE,
    CONF_TRACKER,
    SUBENTRY_RESIDENT,
)
from .coordinator import PresenceArrivalConfigEntry

# Keys whose values never leave the home.
TO_REDACT = {
    CONF_HOST,
    CONF_PORT,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    "latitude",
    "longitude",
    CONF_CONTROLLER_ID,
    CONF_SITE,
    CONF_API_KEY,
    CONF_API_SECRET,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_GOOGLE_API_KEY,
    CONF_HERE_API_KEY,
    CONF_FINGERPRINT,
    CONF_PERSON,
    CONF_TRACKER,
    CONF_PHONE_MAC,
    CONF_PHONE_HOSTNAME,
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: PresenceArrivalConfigEntry
) -> dict[str, Any]:
    """The entry's settings and what the engine last worked out, redacted."""
    coordinator = entry.runtime_data
    data = coordinator.data
    residents = [s for s in entry.subentries.values() if s.subentry_type == SUBENTRY_RESIDENT]
    return {
        "entry_data": async_redact_data(entry.data, TO_REDACT),
        "options": dict(entry.options),
        "residents": [
            async_redact_data(dict(s.data), TO_REDACT) | {"name": f"Resident {n}"}
            for n, s in enumerate(residents, 1)
        ],
        "state": {
            "house": data.house,
            "reason": data.reason,
            "dry_run": data.dry_run,
            "connected": data.connected,
            "journeys_recorded": data.journeys_recorded,
            "learning_in_use": data.learning_in_use,
            "requests_today": data.requests_today,
            "residents": [
                {
                    "name": f"Resident {n}",
                    "in": data.residents[s.subentry_id].is_in,
                    "on_network": data.residents[s.subentry_id].on_network,
                    "whereabouts": data.residents[s.subentry_id].whereabouts,
                    "on_journey": data.residents[s.subentry_id].journey is not None,
                }
                for n, s in enumerate(residents, 1)
            ],
        },
    }
