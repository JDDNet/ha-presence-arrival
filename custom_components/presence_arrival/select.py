"""The House's Presence override: Auto, Home or Away."""

from typing import ClassVar

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_PRESENCE_OVERRIDE, OVERRIDES
from .coordinator import PresenceArrivalConfigEntry, PresenceArrivalCoordinator
from .entity import PresenceArrivalEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PresenceArrivalConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the Presence override."""
    async_add_entities([PresenceOverrideSelect(entry.runtime_data, entry)])


class PresenceOverrideSelect(PresenceArrivalEntity, SelectEntity):
    """Auto, Home or Away; kept in the entry's options, so a restart keeps it."""

    _attr_translation_key = "presence_override"
    _attr_options: ClassVar[list[str]] = list(OVERRIDES)

    def __init__(
        self, coordinator: PresenceArrivalCoordinator, entry: PresenceArrivalConfigEntry
    ) -> None:
        """Attach the select to the House."""
        super().__init__(coordinator, entry, "presence_override")

    @property
    def current_option(self) -> str:
        """The override in force."""
        return self.coordinator.data.override

    async def async_select_option(self, option: str) -> None:
        """Change the override and run the engine at once."""
        await self.coordinator.async_set_option(CONF_PRESENCE_OVERRIDE, option)
