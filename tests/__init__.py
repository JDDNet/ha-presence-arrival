"""Tests of the Presence & Arrival integration, and what they share."""

from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

HOST = "192.0.2.10"  # a documentation address (RFC 5737): never a real device
HOME_LAT, HOME_LON = 51.0, 0.2  # the house, for the tests
ALEX_MAC = "aa:bb:cc:00:00:01"
ALEX_HOSTNAME = "alexs-phone"
SAM_MAC = "aa:bb:cc:00:00:02"


async def setup_integration(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add `entry` to Home Assistant and set it up."""
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
