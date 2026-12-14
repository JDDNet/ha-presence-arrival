"""The base of every Presence & Arrival entity: one device per config entry, data from the coordinator."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PresenceArrivalCoordinator


class PresenceArrivalEntity(CoordinatorEntity[PresenceArrivalCoordinator]):
    """An entity of the device; its name comes from translations (translation_key)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: PresenceArrivalCoordinator, key: str) -> None:
        """Attach the entity to the device; `key` makes its unique ID and is permanent."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.device_id)},
            name=coordinator.data.name,
        )
