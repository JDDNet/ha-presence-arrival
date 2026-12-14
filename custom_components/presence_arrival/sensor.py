"""Sensors of the Presence & Arrival integration: each Resident's, and the House's."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    RestoreSensor,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfLength
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import (
    WHEREABOUTS,
    PresenceArrivalConfigEntry,
    PresenceArrivalCoordinator,
    PresenceData,
    ResidentData,
)
from .entity import PresenceArrivalEntity

# The engine polls for every entity, so entities never update in parallel.
PARALLEL_UPDATES = 0

MODES = ("walking", "cycling", "driving")


@dataclass(frozen=True, kw_only=True)
class ResidentSensorDescription(SensorEntityDescription):
    """A Resident's sensor, and how it reads its value from their data."""

    value_fn: Callable[[ResidentData], Any]
    keep_last: bool = False  # while its source can't be read, show the last value it had


@dataclass(frozen=True, kw_only=True)
class HouseSensorDescription(SensorEntityDescription):
    """A House sensor, and how it reads its value from the engine's data."""

    value_fn: Callable[[PresenceData], Any]


def _on_journey(res: ResidentData, read: Callable[[Any], Any]) -> Any:
    return None if res.journey is None else read(res.journey)


# Each key is permanent: it is part of the sensor's unique ID.
RESIDENT_SENSORS: tuple[ResidentSensorDescription, ...] = (
    ResidentSensorDescription(
        key="whereabouts",
        translation_key="whereabouts",
        device_class=SensorDeviceClass.ENUM,
        options=list(WHEREABOUTS),
        value_fn=lambda res: res.whereabouts,
    ),
    ResidentSensorDescription(
        key="estimated_arrival",
        translation_key="estimated_arrival",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda res: _on_journey(res, lambda j: j.estimated_arrival),
    ),
    ResidentSensorDescription(
        key="certainty",
        translation_key="certainty",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda res: _on_journey(res, lambda j: j.certainty),
    ),
    ResidentSensorDescription(
        key="travel_mode",
        translation_key="travel_mode",
        device_class=SensorDeviceClass.ENUM,
        options=list(MODES),
        value_fn=lambda res: _on_journey(res, lambda j: j.mode.lower()),
    ),
    ResidentSensorDescription(
        key="distance",
        translation_key="distance",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        keep_last=True,
        value_fn=lambda res: res.distance_km,
    ),
)

HOUSE_SENSORS: tuple[HouseSensorDescription, ...] = (
    HouseSensorDescription(
        key="presence_reason",
        translation_key="presence_reason",
        device_class=SensorDeviceClass.ENUM,
        options=["phones", "presence_override"],
        value_fn=lambda data: data.reason,
    ),
    HouseSensorDescription(
        key="journeys_recorded",
        translation_key="journeys_recorded",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.journeys_recorded,
    ),
    *(
        HouseSensorDescription(
            key=f"{service}_requests_today",
            translation_key=f"{service}_requests_today",
            entity_category=EntityCategory.DIAGNOSTIC,
            value_fn=lambda data, service=service: data.requests_today.get(service, 0),
        )
        for service in ("google", "here", "waze")
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PresenceArrivalConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the House's sensors, and each Resident's to their own device."""
    coordinator = entry.runtime_data
    async_add_entities(
        HouseSensor(coordinator, entry, description) for description in HOUSE_SENSORS
    )
    for subentry_id in coordinator.data.residents:
        async_add_entities(
            (
                ResidentSensor(coordinator, entry, description, subentry_id)
                for description in RESIDENT_SENSORS
            ),
            config_subentry_id=subentry_id,
        )


class ResidentSensor(PresenceArrivalEntity, RestoreSensor):
    """A Resident's sensor, described by its entity description."""

    entity_description: ResidentSensorDescription

    def __init__(
        self,
        coordinator: PresenceArrivalCoordinator,
        entry: PresenceArrivalConfigEntry,
        description: ResidentSensorDescription,
        subentry_id: str,
    ) -> None:
        """Read `description`'s value from the Resident's data."""
        super().__init__(coordinator, entry, description.key, subentry_id)
        self.entity_description = description
        self._last_value: str | int | float | datetime | None = None

    async def async_added_to_hass(self) -> None:
        """Pick up the value this sensor had before Home Assistant last stopped."""
        await super().async_added_to_hass()
        if self.entity_description.keep_last and (data := await self.async_get_last_sensor_data()):
            self._last_value = data.native_value

    @property
    def native_value(self) -> str | int | float | datetime | None:
        """The value from the latest run of the engine, else (if kept) the last one it had."""
        value = self.entity_description.value_fn(self.resident)
        if value is None and self.entity_description.keep_last:
            return self._last_value
        if value is not None and self.entity_description.keep_last:
            self._last_value = value
        return value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Which service answered the Estimated arrival: google, here, waze or rough."""
        journey = self.resident.journey
        if self.entity_description.key == "estimated_arrival" and journey is not None:
            return {"service": journey.service}
        return None


class HouseSensor(PresenceArrivalEntity, SensorEntity):
    """A sensor of the House, described by its entity description."""

    entity_description: HouseSensorDescription

    def __init__(
        self,
        coordinator: PresenceArrivalCoordinator,
        entry: PresenceArrivalConfigEntry,
        description: HouseSensorDescription,
    ) -> None:
        """Read `description`'s value from the engine's data."""
        super().__init__(coordinator, entry, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> str | int | None:
        """The value from the latest run of the engine."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Whether the learning is in use yet, beside the count of Journeys."""
        if self.entity_description.key == "journeys_recorded":
            return {"learning_in_use": self.coordinator.data.learning_in_use}
        return None
