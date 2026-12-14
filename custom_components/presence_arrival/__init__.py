"""The Presence & Arrival integration: Knows who is home and who is coming home when, from the home Wi-Fi, phone GPS and travel times."""

from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant

from .coordinator import PresenceArrivalConfigEntry, PresenceArrivalCoordinator

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: PresenceArrivalConfigEntry) -> None:
    """Take back what was kept, run the engine once, then set up the platforms."""
    coordinator = PresenceArrivalCoordinator(hass, entry)
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    async def save_on_stop(_: Event) -> None:
        await coordinator.async_save()

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, save_on_stop))
    entry.async_on_unload(entry.add_update_listener(_async_entry_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def _async_entry_updated(hass: HomeAssistant, entry: PresenceArrivalConfigEntry) -> None:
    """Adding, editing or removing a Resident reloads the entry; the storage keeps everything.

    Only the Residents count: the switch and the select change options, which need no reload.
    """
    if entry.runtime_data.residents_signature() != entry.runtime_data.residents_loaded:
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: PresenceArrivalConfigEntry) -> None:
    """Keep what the logic remembers, then unload the platforms; raises when one cannot unload."""
    await entry.runtime_data.async_save()
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
