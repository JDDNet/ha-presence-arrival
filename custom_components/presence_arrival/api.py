"""Client for the local HTTP API of a Presence & Arrival device.

The protocol lives here, apart from Home Assistant: the client takes an
injected aiohttp session, raises only its own errors and returns plain
dataclasses, so it can move into a PyPI library unchanged. Nothing here
imports homeassistant.

The example device answers GET http://<host>/api/status with
{"id": "<stable device ID>", "name": "<device name>", "value": <number>}.
"""

from dataclasses import dataclass
from typing import Any

import aiohttp
from yarl import URL

STATUS_PATH = "/api/status"
TIMEOUT = aiohttp.ClientTimeout(total=10)


class PresenceArrivalError(Exception):
    """Any failure of the client."""


class PresenceArrivalConnectionError(PresenceArrivalError):
    """The device cannot be reached at its host, or answered with an HTTP error."""


class PresenceArrivalDataError(PresenceArrivalError):
    """The device answered with data the client does not understand."""


@dataclass(frozen=True, slots=True)
class PresenceArrivalStatus:
    """What the device reports."""

    device_id: str  # stable: survives restarts and address changes
    name: str
    value: float


class PresenceArrivalClient:
    """Reads a Presence & Arrival device at a host on the local network."""

    def __init__(self, host: str, session: aiohttp.ClientSession) -> None:
        """Talk to the device at `host` (a hostname or IP address) through `session`."""
        self.host = host
        self._session = session

    async def async_get_status(self) -> PresenceArrivalStatus:
        """Read the device's ID, name and value."""
        try:
            # URL.build refuses a host holding a scheme, port, path or space.
            url = URL.build(scheme="http", host=self.host, path=STATUS_PATH)
        except ValueError as err:
            raise PresenceArrivalConnectionError(f"Invalid host: {err}") from err
        try:
            async with self._session.get(url, timeout=TIMEOUT) as response:
                response.raise_for_status()
                # Any content type: a body that is not JSON is a data error, below.
                data = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise PresenceArrivalConnectionError(f"Cannot read {STATUS_PATH}: {err}") from err
        except ValueError as err:
            raise PresenceArrivalDataError(f"{STATUS_PATH} is not JSON") from err
        return _parse_status(data)


def _parse_status(data: Any) -> PresenceArrivalStatus:
    """Check every field before anything else uses it."""
    if not isinstance(data, dict):
        raise PresenceArrivalDataError(f"{STATUS_PATH} is not a JSON object")
    device_id, name, value = data.get("id"), data.get("name"), data.get("value")
    if not isinstance(device_id, str) or not device_id.strip():
        raise PresenceArrivalDataError("the device sent no ID")
    if not isinstance(name, str):
        raise PresenceArrivalDataError("the device sent no name")
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise PresenceArrivalDataError("the device sent no numeric value")
    return PresenceArrivalStatus(device_id=device_id.strip(), name=name, value=float(value))
