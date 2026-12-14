"""Constants of the Presence & Arrival integration."""

import logging
from datetime import timedelta
from typing import Final

DOMAIN: Final = "presence_arrival"
LOGGER = logging.getLogger(__package__)

# How often the coordinator polls the device. The integration fixes it: the
# config flow must not ask for it.
SCAN_INTERVAL: Final = timedelta(seconds=30)
