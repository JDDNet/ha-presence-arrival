"""Sensor platform of the Presence & Arrival integration: one sensor per entry of SENSORS."""

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import PresenceArrivalStatus
from .coordinator import PresenceArrivalConfigEntry, PresenceArrivalCoordinator
from .entity import PresenceArrivalEntity

# The coordinator polls for every entity, so entities never update in parallel.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PresenceArrivalSensorEntityDescription(SensorEntityDescription):
    """A sensor, and how it reads its value from the device's status."""

    value_fn: Callable[[PresenceArrivalStatus], float | None]


# Each key is permanent: it is part of the sensor's unique ID.
SENSORS: tuple[PresenceArrivalSensorEntityDescription, ...] = (
    PresenceArrivalSensorEntityDescription(
        key="value",
        translation_key="value",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda status: status.value,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PresenceArrivalConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one sensor per description."""
    coordinator = entry.runtime_data
    async_add_entities(PresenceArrivalSensor(coordinator, description) for description in SENSORS)


class PresenceArrivalSensor(PresenceArrivalEntity, SensorEntity):
    """A sensor of the device, described by its entity description."""

    entity_description: PresenceArrivalSensorEntityDescription

    def __init__(
        self,
        coordinator: PresenceArrivalCoordinator,
        description: PresenceArrivalSensorEntityDescription,
    ) -> None:
        """Read `description`'s value from `coordinator`."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | None:
        """The value from the device's latest status."""
        return self.entity_description.value_fn(self.coordinator.data)
