"""Constants of the Presence & Arrival integration."""

import logging
from datetime import timedelta
from typing import Final

DOMAIN: Final = "presence_arrival"
LOGGER = logging.getLogger(__package__)

# How often the engine runs: it reads the sources, works out who is in and the
# Journeys, and asks for travel times. The integration fixes it: the config flow
# must not ask for it.
SCAN_INTERVAL: Final = timedelta(minutes=1)

# The events the integration fires (both are in the logbook).
EVENT_ARRIVAL: Final = "presence_arrival_arrival"
EVENT_JOURNEY_ENDED: Final = "presence_arrival_journey_ended"

# What is kept in the integration's storage across restarts and reloads.
STORAGE_VERSION: Final = 1

# Keys of the config entry's `data`. Credentials live only here, never in
# `options` or a subentry. Each service has its own dict.
CONF_HOME: Final = "home"
CONF_OMADA: Final = "omada"
CONF_OPNSENSE: Final = "opnsense"
CONF_TRAVEL_TIME: Final = "travel_time"
CONF_USE_OMADA: Final = "use_omada"
CONF_USE_OPNSENSE: Final = "use_opnsense"
CONF_CONTROLLER_ID: Final = "controller_id"
CONF_SITE: Final = "site"
CONF_API_KEY: Final = "api_key"
CONF_API_SECRET: Final = "api_secret"
CONF_CLIENT_ID: Final = "client_id"
CONF_CLIENT_SECRET: Final = "client_secret"
CONF_GOOGLE_API_KEY: Final = "google_api_key"
CONF_HERE_API_KEY: Final = "here_api_key"
CONF_FINGERPRINT: Final = "fingerprint"

# Keys of a Resident's subentry data.
SUBENTRY_RESIDENT: Final = "resident"
CONF_PERSON: Final = "person"
CONF_TRACKER: Final = "tracker"
CONF_PHONE_MAC: Final = "phone_mac"
CONF_PHONE_HOSTNAME: Final = "phone_hostname"

# Keys of the entry's options (Configure).
CONF_DRY_RUN: Final = "dry_run"
CONF_PRESENCE_OVERRIDE: Final = "presence_override"
CONF_AWAY_AFTER_MINUTES: Final = "away_after_minutes"
CONF_ADVANCED: Final = "advanced"
OVERRIDES: Final = ("auto", "home", "away")
DEFAULT_OPTIONS: Final = {
    CONF_DRY_RUN: True,  # on at first setup: nothing should act on Presence until go-live
    CONF_PRESENCE_OVERRIDE: "auto",
    CONF_AWAY_AFTER_MINUTES: 10,
}

# The credentials a reauth can ask for again: `credential` in its context.
CREDENTIALS: Final = ("omada", "opnsense", "google", "here")
