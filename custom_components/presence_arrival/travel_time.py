"""Travel-time clients: Google Routes, HERE Routing v8 and Waze.

Each client answers one question, the seconds a Resident needs to get from one
point to another in a Travel mode, or raises one of this package's own errors.
Google and HERE also have a cheap key check (`async_check_key`) for the setup
wizard: one tiny route, asking for the duration only. Waze takes no key, and
drives only. Like api.py, nothing here imports Home Assistant.

The libraries are Home Assistant's own, at its pins. Errors carry only the kind
of failure: never a key, coordinate or the library's message, and a failure is
raised `from None` so no traceback holds the request URL (HERE sends its key in
the query string).
"""

from enum import StrEnum
from typing import Any

import aiohttp
import httpx
from google_maps_routing_api import (
    GoogleMapsRoutingApi,
    GoogleMapsRoutingApiAuthError,
    GoogleMapsRoutingApiConnectionError,
    GoogleMapsRoutingApiError,
    GoogleMapsRoutingApiResponseError,
    RoutingPreference,
)
from google_maps_routing_api import TravelMode as GoogleTravelMode
from here_routing import (
    HERERoutingApi,
    HERERoutingConnectionError,
    HERERoutingError,
    HERERoutingTooManyRequestsError,
    HERERoutingUnauthorizedError,
    Place,
    Return,
    TransportMode,
)
from pywaze.route_calculator import WazeRouteCalculator, WRCError, WRCTimeoutError

from .api import PresenceArrivalConnectionError, PresenceArrivalDataError, PresenceArrivalError

# Two points a few metres apart: the cheapest route a key check can ask for.
_CHECK_ORIGIN = (51.5007, -0.1246)
_CHECK_DESTINATION = (51.5010, -0.1246)
_GOOGLE_DURATION_ONLY = "routes.duration"
# Google reasons (in the error details) that mean the API is off, not the key bad.
_GOOGLE_API_OFF_REASONS = frozenset({"SERVICE_DISABLED", "API_KEY_SERVICE_BLOCKED"})
_GOOGLE_RATE_LIMITED_STATUS = "RESOURCE_EXHAUSTED"
_HTTP_FORBIDDEN = 403
_HTTP_TOO_MANY_REQUESTS = 429


class TravelMode(StrEnum):
    """How a Resident is getting home (buses and trains count as Driving)."""

    WALKING = "walking"
    CYCLING = "cycling"
    DRIVING = "driving"


class TravelTimeError(PresenceArrivalError):
    """A travel-time service did not give a time."""


class TravelTimeAuthError(TravelTimeError):
    """The service refused the key: it is wrong, revoked or restricted."""


class TravelTimeApiNotEnabledError(TravelTimeError):
    """The key is fine, but the service's API is not enabled for it."""


class TravelTimeRateLimitedError(TravelTimeError):
    """The service says there have been too many requests."""


class TravelTimeUnsupportedModeError(TravelTimeError):
    """The service cannot route in that Travel mode."""


Point = tuple[float, float]  # latitude, longitude

_GOOGLE_MODES = {
    TravelMode.WALKING: GoogleTravelMode.WALK,
    TravelMode.CYCLING: GoogleTravelMode.BICYCLE,
    TravelMode.DRIVING: GoogleTravelMode.DRIVE,
}
_HERE_MODES = {
    TravelMode.WALKING: TransportMode.PEDESTRIAN,
    TravelMode.CYCLING: TransportMode.BICYCLE,
    TravelMode.DRIVING: TransportMode.CAR,
}


class GoogleTravelTimeClient:
    """Google Routes (computeRoutes), through the library Home Assistant uses."""

    def __init__(self, session: aiohttp.ClientSession, api_key: str) -> None:
        """Route with `api_key` through `session`."""
        self._api = GoogleMapsRoutingApi(session, api_key)

    async def async_get_travel_time(
        self, origin: Point, destination: Point, mode: TravelMode = TravelMode.DRIVING
    ) -> int:
        """Return the seconds to get from `origin` to `destination` in `mode`."""
        return await self._async_route(origin, destination, mode)

    async def async_check_key(self) -> None:
        """Raise a TravelTimeError unless the key works and the Routes API is enabled."""
        await self._async_route(_CHECK_ORIGIN, _CHECK_DESTINATION, TravelMode.DRIVING)

    async def _async_route(self, origin: Point, destination: Point, mode: TravelMode) -> int:
        try:
            response = await self._api.async_compute_routes(
                origin=f"{origin[0]},{origin[1]}",
                destination=f"{destination[0]},{destination[1]}",
                travel_mode=_GOOGLE_MODES[mode],
                # Google refuses a routing preference for walking and cycling.
                routing_preference=(
                    RoutingPreference.TRAFFIC_AWARE if mode is TravelMode.DRIVING else None
                ),
                field_mask=_GOOGLE_DURATION_ONLY,
            )
        except GoogleMapsRoutingApiAuthError as err:
            if err.reason in _GOOGLE_API_OFF_REASONS:
                raise TravelTimeApiNotEnabledError("The Routes API is not enabled") from None
            raise TravelTimeAuthError("Google refused the API key") from None
        except GoogleMapsRoutingApiConnectionError:
            raise PresenceArrivalConnectionError("Cannot reach Google Routes") from None
        except GoogleMapsRoutingApiResponseError as err:
            if err.status == _GOOGLE_RATE_LIMITED_STATUS:
                raise TravelTimeRateLimitedError("Google Routes is rate limiting") from None
            if err.reason in _GOOGLE_API_OFF_REASONS:
                raise TravelTimeApiNotEnabledError("The Routes API is not enabled") from None
            raise PresenceArrivalDataError("Google Routes refused the request") from None
        except GoogleMapsRoutingApiError:
            raise PresenceArrivalDataError("Google Routes sent an unusable reply") from None
        if not response.routes or response.routes[0].duration is None:
            raise PresenceArrivalDataError("Google Routes found no route")
        return round(response.routes[0].duration.total_seconds())


class HereTravelTimeClient:
    """HERE Routing v8, through `here-routing`."""

    def __init__(self, session: aiohttp.ClientSession, api_key: str) -> None:
        """Route with `api_key` through `session`."""
        self._api = HERERoutingApi(api_key, session=session)

    async def async_get_travel_time(
        self, origin: Point, destination: Point, mode: TravelMode = TravelMode.DRIVING
    ) -> int:
        """Return the seconds to get from `origin` to `destination` in `mode`."""
        return await self._async_route(origin, destination, mode)

    async def async_check_key(self) -> None:
        """Raise a TravelTimeError unless the key works and Routing is enabled for it."""
        await self._async_route(_CHECK_ORIGIN, _CHECK_DESTINATION, TravelMode.DRIVING)

    async def _async_route(self, origin: Point, destination: Point, mode: TravelMode) -> int:
        try:
            response = await self._api.route(
                transport_mode=_HERE_MODES[mode],
                origin=Place(*origin),
                destination=Place(*destination),
                return_values=[Return.SUMMARY],
            )
        except HERERoutingUnauthorizedError:
            raise TravelTimeAuthError("HERE refused the API key") from None
        except HERERoutingTooManyRequestsError:
            raise TravelTimeRateLimitedError("HERE is rate limiting") from None
        except HERERoutingConnectionError:
            raise PresenceArrivalConnectionError("Cannot reach HERE Routing") from None
        except HERERoutingError as err:
            if err.args and err.args[0] == _HTTP_FORBIDDEN:
                raise TravelTimeApiNotEnabledError(
                    "HERE Routing is not enabled for the key"
                ) from None
            if err.args and err.args[0] == _HTTP_TOO_MANY_REQUESTS:
                raise TravelTimeRateLimitedError("HERE is rate limiting") from None
            raise PresenceArrivalDataError("HERE Routing refused the request") from None
        except KeyError, ValueError, TypeError:
            raise PresenceArrivalDataError("HERE Routing sent an unusable reply") from None
        return _here_seconds(response)


def _here_seconds(response: Any) -> int:
    try:
        sections = response["routes"][0]["sections"]
        seconds = sum(section["summary"]["duration"] for section in sections)
    except KeyError, IndexError, TypeError:
        raise PresenceArrivalDataError("HERE Routing sent an unusable reply") from None
    if isinstance(seconds, bool) or not isinstance(seconds, int | float) or not sections:
        raise PresenceArrivalDataError("HERE Routing sent an unusable reply")
    return round(seconds)


class WazeTravelTimeClient:
    """Waze, through `pywaze`. It needs no key and routes for Driving only."""

    def __init__(self, region: str = "EU", client: httpx.AsyncClient | None = None) -> None:
        """Route in `region` (US, NA, EU, IL or AU), through `client` when given."""
        self._calculator = WazeRouteCalculator(region=region, client=client)

    async def async_get_travel_time(
        self, origin: Point, destination: Point, mode: TravelMode = TravelMode.DRIVING
    ) -> int:
        """Return the seconds to get from `origin` to `destination`, driving."""
        if mode is not TravelMode.DRIVING:
            raise TravelTimeUnsupportedModeError("Waze routes for driving only")
        try:
            routes = await self._calculator.calc_routes(
                f"{origin[0]},{origin[1]}", f"{destination[0]},{destination[1]}"
            )
        except WRCTimeoutError, httpx.HTTPError:
            raise PresenceArrivalConnectionError("Cannot reach Waze") from None
        except WRCError:
            raise PresenceArrivalDataError("Waze gave no route") from None
        except KeyError, IndexError, TypeError, ValueError:
            raise PresenceArrivalDataError("Waze sent an unusable reply") from None
        if not routes:
            raise PresenceArrivalDataError("Waze found no route")
        return round(routes[0].duration * 60)  # pywaze counts minutes
