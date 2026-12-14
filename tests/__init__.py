"""Tests of the Presence & Arrival integration, and what they share."""

from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.presence_arrival.api import PresenceArrivalStatus

HOST = "192.0.2.10"  # a documentation address (RFC 5737): never a real device
DEVICE_ID = "demo-0001"
STATUS = PresenceArrivalStatus(device_id=DEVICE_ID, name="Demo", value=21.5)


async def setup_integration(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add `entry` to Home Assistant and set it up."""
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
