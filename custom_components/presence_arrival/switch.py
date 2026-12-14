"""The House's dry run: on, everything is worked out and shown, but nothing should act on it."""

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_DRY_RUN
from .coordinator import PresenceArrivalConfigEntry, PresenceArrivalCoordinator
from .entity import PresenceArrivalEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PresenceArrivalConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the dry run switch."""
    async_add_entities([DryRunSwitch(entry.runtime_data, entry)])


class DryRunSwitch(PresenceArrivalEntity, SwitchEntity):
    """On at first setup. The integration's own entities still say what it really thinks."""

    _attr_translation_key = "dry_run"

    def __init__(
        self, coordinator: PresenceArrivalCoordinator, entry: PresenceArrivalConfigEntry
    ) -> None:
        """Attach the switch to the House."""
        super().__init__(coordinator, entry, "dry_run")

    @property
    def is_on(self) -> bool:
        """Whether the dry run is on."""
        return self.coordinator.data.dry_run

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the dry run on."""
        await self.coordinator.async_set_option(CONF_DRY_RUN, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the dry run off: Presence goes live."""
        await self.coordinator.async_set_option(CONF_DRY_RUN, False)
