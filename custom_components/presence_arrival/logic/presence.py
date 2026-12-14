"""Who is in, and the house's Home or Away (ADR 0016).

On the network means in at once. A Resident is out only while their phone's
location says out and they are off the network. An unknown or out-of-date
location counts as in. When the network can't be read, location alone decides.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from . import state

LOCATION_MAX_AGE = timedelta(hours=2)

House = Literal["home", "away"]
Override = Literal["auto", "home", "away"]


@dataclass(frozen=True)
class Client:
    """A device the network reports: its MAC and, when known, its hostname."""

    mac: str
    hostname: str | None = None


@dataclass(frozen=True)
class Resident:
    """A Resident and the phone that follows them."""

    name: str
    mac: str
    hostname: str | None = None


@dataclass(frozen=True)
class Location:
    """A phone's location: "home", "not_home" or "unknown", and when it was last updated."""

    state: str
    updated: datetime | None


@dataclass(frozen=True)
class PhoneMatch:
    """Whether the phone is on the network, and the MAC to store for it from now on."""

    on_network: bool
    mac: str


def _mac(mac: str) -> str:
    return mac.lower().replace("-", ":")


def match_phone(resident: Resident, clients: list[Client]) -> PhoneMatch:
    """Match by MAC first, then by hostname (which updates the stored MAC).

    A hostname matching more than one client doesn't count.
    """
    stored = _mac(resident.mac)
    if any(_mac(c.mac) == stored for c in clients):
        return PhoneMatch(True, stored)
    if resident.hostname:
        name = resident.hostname.lower()
        named = [c for c in clients if c.hostname and c.hostname.lower() == name]
        if len(named) == 1:
            return PhoneMatch(True, _mac(named[0].mac))
    return PhoneMatch(False, stored)


def on_network(
    resident: Resident, omada: list[Client] | None, arp: list[Client] | None
) -> bool | None:
    """Whether the phone is on the network: Omada if it answers, else ARP, else unknown (None)."""
    clients = omada if omada is not None else arp
    if clients is None:
        return None
    return match_phone(resident, clients).on_network


def resident_is_in(
    on_the_network: bool | None,
    location: Location | None,
    now: datetime,
    max_age: timedelta = LOCATION_MAX_AGE,
) -> bool:
    """Whether a Resident is in."""
    if on_the_network:
        return True
    if (
        location is None
        or location.state in ("home", "unknown", "unavailable")
        or location.updated is None
    ):
        return True
    return now - location.updated > max_age


@dataclass(frozen=True)
class Decision:
    """The house's state, and whether to act on it (False in a dry run)."""

    house: House
    apply: bool


class HouseTracker:
    """The house is Away once every Resident has been out for the minutes before Away."""

    def __init__(self, minutes_before_away: int) -> None:
        self._wait = timedelta(minutes=minutes_before_away)
        self._all_out_since: datetime | None = None

    def dump(self) -> dict[str, Any]:
        """What to keep across a restart: since when everyone has been out."""
        return state.encode({"all_out_since": self._all_out_since})

    def load(self, saved: dict[str, Any]) -> None:
        """Take back what `dump` kept."""
        self._all_out_since = state.decode(saved).get("all_out_since")

    def update(
        self,
        now: datetime,
        residents_in: list[bool],
        override: Override = "auto",
        dry_run: bool = False,
    ) -> Decision:
        """Take the Residents' in/out and decide Home or Away."""
        if any(residents_in) or not residents_in:
            self._all_out_since = None
        elif self._all_out_since is None:
            self._all_out_since = now
        if override != "auto":
            house: House = override
        elif self._all_out_since is not None and now - self._all_out_since >= self._wait:
            house = "away"
        else:
            house = "home"
        return Decision(house, not dry_run)
