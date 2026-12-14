"""Binary sensors of the Presence & Arrival integration: who is in and on the network, the House's occupancy, source health."""

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_OMADA, CONF_OPNSENSE
from .coordinator import (
    PresenceArrivalConfigEntry,
    PresenceArrivalCoordinator,
    PresenceData,
    ResidentData,
)
from .entity import PresenceArrivalEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ResidentBinarySensorDescription(BinarySensorEntityDescription):
    """A Resident's binary sensor, and how it reads its value."""

    value_fn: Callable[[ResidentData], bool | None]


@dataclass(frozen=True, kw_only=True)
class HouseBinarySensorDescription(BinarySensorEntityDescription):
    """A House binary sensor, and how it reads its value."""

    value_fn: Callable[[PresenceData], bool | None]


RESIDENT_BINARY_SENSORS: tuple[ResidentBinarySensorDescription, ...] = (
    ResidentBinarySensorDescription(
        key="in",
        translation_key="in",
        device_class=BinarySensorDeviceClass.PRESENCE,
        value_fn=lambda res: res.is_in,
    ),
    ResidentBinarySensorDescription(
        key="on_network",
        translation_key="on_network",
        device_class=BinarySensorDeviceClass.PRESENCE,
        value_fn=lambda res: res.on_network,
    ),
)

HOUSE_BINARY_SENSORS: tuple[HouseBinarySensorDescription, ...] = (
    HouseBinarySensorDescription(
        key="occupied",
        translation_key="occupied",
        device_class=BinarySensorDeviceClass.OCCUPANCY,
        value_fn=lambda data: data.house == "home",
    ),
    HouseBinarySensorDescription(
        key="omada_connected",
        translation_key="omada_connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.connected.get(CONF_OMADA),
    ),
    HouseBinarySensorDescription(
        key="opnsense_connected",
        translation_key="opnsense_connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.connected.get(CONF_OPNSENSE),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PresenceArrivalConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the House's binary sensors, and each Resident's to their own device."""
    coordinator = entry.runtime_data
    async_add_entities(
        HouseBinarySensor(coordinator, entry, description) for description in HOUSE_BINARY_SENSORS
    )
    for subentry_id in coordinator.data.residents:
        async_add_entities(
            (
                ResidentBinarySensor(coordinator, entry, description, subentry_id)
                for description in RESIDENT_BINARY_SENSORS
            ),
            config_subentry_id=subentry_id,
        )


class ResidentBinarySensor(PresenceArrivalEntity, BinarySensorEntity):
    """A Resident's binary sensor, described by its entity description."""

    entity_description: ResidentBinarySensorDescription

    def __init__(
        self,
        coordinator: PresenceArrivalCoordinator,
        entry: PresenceArrivalConfigEntry,
        description: ResidentBinarySensorDescription,
        subentry_id: str,
    ) -> None:
        """Read `description`'s value from the Resident's data."""
        super().__init__(coordinator, entry, description.key, subentry_id)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """The value from the latest run of the engine."""
        return self.entity_description.value_fn(self.resident)

    @property
    def available(self) -> bool:
        """On the network is unavailable when neither source can be read."""
        if self.entity_description.key == "on_network" and self.resident.on_network is None:
            return False
        return super().available


class HouseBinarySensor(PresenceArrivalEntity, BinarySensorEntity):
    """A binary sensor of the House, described by its entity description."""

    entity_description: HouseBinarySensorDescription

    def __init__(
        self,
        coordinator: PresenceArrivalCoordinator,
        entry: PresenceArrivalConfigEntry,
        description: HouseBinarySensorDescription,
    ) -> None:
        """Read `description`'s value from the engine's data."""
        super().__init__(coordinator, entry, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """The value from the latest run of the engine."""
        return self.entity_description.value_fn(self.coordinator.data)
