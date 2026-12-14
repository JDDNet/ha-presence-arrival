"""Describes the Arrival and Journey ended events in the logbook."""

from collections.abc import Callable
from typing import Any

from homeassistant.components.logbook import LOGBOOK_ENTRY_MESSAGE, LOGBOOK_ENTRY_NAME
from homeassistant.core import Event, HomeAssistant, callback

from .const import DOMAIN, EVENT_ARRIVAL, EVENT_JOURNEY_ENDED

OUTCOMES = {"arrived": "arrived", "dropped": "was dropped", "cut": "was cut short"}


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[[str, str, Callable[[Event], dict[str, Any]]], None],
) -> None:
    """Describe the integration's events."""

    @callback
    def arrival(event: Event) -> dict[str, Any]:
        return {
            LOGBOOK_ENTRY_NAME: event.data["resident"],
            LOGBOOK_ENTRY_MESSAGE: "arrived home",
        }

    @callback
    def journey_ended(event: Event) -> dict[str, Any]:
        return {
            LOGBOOK_ENTRY_NAME: event.data["resident"],
            LOGBOOK_ENTRY_MESSAGE: f"Journey {OUTCOMES.get(event.data['outcome'], 'ended')}",
        }

    async_describe_event(DOMAIN, EVENT_ARRIVAL, arrival)
    async_describe_event(DOMAIN, EVENT_JOURNEY_ENDED, journey_ended)
