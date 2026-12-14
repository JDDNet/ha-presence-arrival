"""Travel-time services: reading their replies, and the daily caps and skips (ADR 0011).

Google, HERE and Waze are asked in that order; a service that fails is skipped for a while,
and each is asked no more than its daily cap, as a hard limit.
"""

from datetime import date, datetime, timedelta
from typing import Any

SERVICES = ("google", "here", "waze")
MAX_SECONDS = 86400


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _google(resp: dict) -> float | None:
    content = resp.get("content")
    if resp.get("status") != 200 or not isinstance(content, dict):
        return None
    routes = content.get("routes")
    if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
        return None
    duration = routes[0].get("duration")
    if not isinstance(duration, str):
        return None
    try:
        return float(duration.removesuffix("s"))
    except ValueError:
        return None


def _here(resp: dict) -> float | None:
    content = resp.get("content")
    if resp.get("status") != 200 or not isinstance(content, dict):
        return None
    routes = content.get("routes")
    if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
        return None
    sections = routes[0].get("sections")
    if not isinstance(sections, list) or not sections:
        return None
    total = 0.0
    for section in sections:
        summary = section.get("summary") if isinstance(section, dict) else None
        duration = summary.get("duration") if isinstance(summary, dict) else None
        if not _number(duration):
            return None
        total += duration
    return total


def _waze(resp: dict) -> float | None:
    routes = resp.get("routes")
    if isinstance(routes, dict):
        routes = list(routes.values())
    if not isinstance(routes, list) or not routes or not all(isinstance(r, dict) for r in routes):
        return None
    minutes = [r["duration"] for r in routes if _number(r.get("duration"))]
    return min(minutes) * 60 if minutes else None


def parse_travel_time(service: str, resp: dict | None) -> int | None:
    """A service's reply in seconds, or None when it failed or the answer is out of range.

    google and here: the REST reply as {"status", "content"}; waze: the
    waze_travel_time.get_travel_times reply, whose durations are minutes.
    """
    if not isinstance(resp, dict):
        return None
    reader = {"google": _google, "here": _here, "waze": _waze}.get(service)
    seconds = reader(resp) if reader else None
    if seconds is None or not 0 <= seconds < MAX_SECONDS:
        return None
    return round(seconds)


class ServiceBudget:
    """Which services may be asked now: under their daily cap, not skipped, and fit for the Travel mode."""

    def __init__(
        self,
        services: tuple[str, ...] = SERVICES,
        daily_cap: int = 250,
        skip: timedelta = timedelta(minutes=30),
    ) -> None:
        self._services = services
        self._cap = daily_cap
        self._skip = skip
        self._day: date | None = None
        self._asked: dict[str, int] = {}
        self._pending: dict[str, int] = {}
        self._skipped_until: dict[str, datetime] = {}

    def dump(self) -> dict[str, Any]:
        """What to keep across a restart: today's count and the skips."""
        return {
            "day": self._day,
            "asked": dict(self._asked),
            "skipped_until": dict(self._skipped_until),
        }

    def load(self, state: dict[str, Any]) -> None:
        """Take back what `dump` kept."""
        self._day = state.get("day")
        self._asked = dict(state.get("asked", {}))
        self._skipped_until = dict(state.get("skipped_until", {}))
        self._pending = {}

    def _roll(self, now: datetime) -> None:
        if self._day != now.date():
            self._day = now.date()
            self._asked = {}
            self._pending = {}

    def asked_today(self, service: str, now: datetime) -> int:
        """How many times the service was asked today."""
        self._roll(now)
        return self._asked.get(service, 0)

    def allowed(self, now: datetime, mode: str) -> list[str]:
        """The services to try, in order. Waze has no walking or cycling routes."""
        self._roll(now)
        return [
            s
            for s in self._services
            if self._asked.get(s, 0) + self._pending.get(s, 0) < self._cap
            and self._skipped_until.get(s, now) <= now
            and (s != "waze" or mode == "Driving")
        ]

    def reserve(self, service: str, now: datetime) -> None:
        """Hold one ask of the service for an Ask handed out but not yet answered."""
        self._roll(now)
        self._pending[service] = self._pending.get(service, 0) + 1

    def release_pending(self) -> None:
        """Forget the holds: each update's Asks are answered before the next one."""
        self._pending = {}

    def record(self, service: str, ok: bool, now: datetime) -> None:
        """Count an ask; a failure skips the service for a while."""
        self._roll(now)
        self._asked[service] = self._asked.get(service, 0) + 1
        if self._pending.get(service, 0) > 0:
            self._pending[service] -= 1
        if ok:
            self._skipped_until.pop(service, None)
        else:
            self._skipped_until[service] = now + self._skip
