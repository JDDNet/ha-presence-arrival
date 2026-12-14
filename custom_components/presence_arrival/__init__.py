"""The Presence & Arrival integration: Knows who is home and who is coming home when, from the home Wi-Fi, phone GPS and travel times."""

from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import PresenceArrivalClient
from .coordinator import PresenceArrivalConfigEntry, PresenceArrivalCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: PresenceArrivalConfigEntry) -> None:
    """Connect to the device, read it once, then set up the platforms."""
    client = PresenceArrivalClient(entry.data[CONF_HOST], async_get_clientsession(hass))
    coordinator = PresenceArrivalCoordinator(hass, entry, client)
    # Raises ConfigEntryNotReady when the device does not answer: Home Assistant retries.
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: PresenceArrivalConfigEntry) -> None:
    """Unload the platforms; raises when one cannot unload."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
