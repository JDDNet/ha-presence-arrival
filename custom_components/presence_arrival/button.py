"""The House's Reset learning button."""

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import PresenceArrivalConfigEntry, PresenceArrivalCoordinator
from .entity import PresenceArrivalEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PresenceArrivalConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the Reset learning button."""
    async_add_entities([ResetLearningButton(entry.runtime_data, entry)])


class ResetLearningButton(PresenceArrivalEntity, ButtonEntity):
    """Forget the Journeys and the learned corrections."""

    _attr_translation_key = "reset_learning"

    def __init__(
        self, coordinator: PresenceArrivalCoordinator, entry: PresenceArrivalConfigEntry
    ) -> None:
        """Attach the button to the House."""
        super().__init__(coordinator, entry, "reset_learning")

    async def async_press(self) -> None:
        """Forget what the Journeys taught."""
        await self.coordinator.async_reset_learning()
