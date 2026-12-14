"""Polls the device once for every entity of the Presence & Arrival integration."""

from typing import override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import PresenceArrivalClient, PresenceArrivalError, PresenceArrivalStatus
from .const import DOMAIN, LOGGER, SCAN_INTERVAL

# A config entry whose runtime_data is the coordinator. It lives here, not in
# __init__.py, so the platforms can import it without a circular import.
type PresenceArrivalConfigEntry = ConfigEntry[PresenceArrivalCoordinator]


class PresenceArrivalCoordinator(DataUpdateCoordinator[PresenceArrivalStatus]):
    """Reads the device every SCAN_INTERVAL; its entities read `data`."""

    config_entry: PresenceArrivalConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: PresenceArrivalConfigEntry,
        client: PresenceArrivalClient,
    ) -> None:
        """Poll the device through `client` for `config_entry`."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        # The config flow set the entry's unique ID from the device's stable ID.
        assert config_entry.unique_id is not None
        self.device_id: str = config_entry.unique_id

    @override
    async def _async_update_data(self) -> PresenceArrivalStatus:
        """Fetch the device's status; a failure marks every entity unavailable."""
        try:
            return await self.client.async_get_status()
        except PresenceArrivalError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
            ) from err
