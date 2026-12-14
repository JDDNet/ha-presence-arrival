"""Client for the OPNsense ARP table: which MAC addresses the firewall has seen lately.

HTTP Basic auth over HTTPS (API key as user, secret as password). A departed
phone can stay in the table for 20 minutes. See docs/research/network-presence-apis.md
in has-heat.
"""

from dataclasses import dataclass
from typing import Any

import aiohttp

from .api import PresenceArrivalDataError
from .transport import SecureTransport, normalize_mac

ARP_PATH = "/api/diagnostics/interface/search_arp"


@dataclass(frozen=True, slots=True)
class ArpEntry:
    """A row of the ARP table."""

    mac: str  # lower case, colon separated
    expired: bool
    expires: int | None  # seconds left


class OpnsenseClient:
    """Reads the ARP table of an OPNsense firewall."""

    def __init__(self, transport: SecureTransport, api_key: str, api_secret: str) -> None:
        """Authenticate with an API key and secret."""
        self._transport = transport
        self._auth = aiohttp.BasicAuth(api_key, api_secret)

    async def async_get_arp(self) -> list[ArpEntry]:
        """Read the ARP table."""
        body = await self._transport.request_json(
            "GET", ARP_PATH, auth=self._auth, params={"current": 1, "rowCount": -1}
        )
        if not isinstance(body, dict) or not isinstance(body.get("rows"), list):
            raise PresenceArrivalDataError("The ARP table is not a list of rows")
        return [_parse_row(row) for row in body["rows"]]


def _parse_row(row: Any) -> ArpEntry:
    if not isinstance(row, dict):
        raise PresenceArrivalDataError("An ARP row is not an object")
    expired, expires = row.get("expired"), row.get("expires")
    if not isinstance(expired, bool):
        raise PresenceArrivalDataError("An ARP row has no expired flag")
    if isinstance(expires, bool) or not isinstance(expires, int | None):
        raise PresenceArrivalDataError("An ARP row has a malformed expiry")
    return ArpEntry(mac=normalize_mac(row.get("mac")), expired=expired, expires=expires)
