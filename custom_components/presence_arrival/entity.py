"""The base of every Presence & Arrival entity: a Resident's device or the House, data from the engine."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PresenceArrivalConfigEntry, PresenceArrivalCoordinator, ResidentData

HOUSE = "House"


class PresenceArrivalEntity(CoordinatorEntity[PresenceArrivalCoordinator], RestoreEntity):
    """An entity of the House, or of a Resident when given their subentry's ID.

    Every entity can restore its last state; a sensor whose source can't be read at startup
    shows its last value (see `keep_last` in sensor.py). Its name comes from translations (translation_key), and its entity ID from its
    device's name: `<device>_<name>`.
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: PresenceArrivalCoordinator,
        entry: PresenceArrivalConfigEntry,
        key: str,
        subentry_id: str | None = None,
    ) -> None:
        """Attach the entity to its device; `key` makes its unique ID and is permanent."""
        super().__init__(coordinator)
        self.subentry_id = subentry_id
        if subentry_id is None:
            self._attr_unique_id = f"{entry.entry_id}_{key}"
            self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=HOUSE)
        else:
            self._attr_unique_id = f"{subentry_id}_{key}"
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, subentry_id)}, name=entry.subentries[subentry_id].title
            )

    @property
    def resident(self) -> ResidentData:
        """The Resident this entity is of."""
        assert self.subentry_id is not None
        return self.coordinator.data.residents[self.subentry_id]
