"""Journeys: a Resident heading home while the house is Away (ADR 0011).

From the Companion tracker's GPS and the home zone (no Proximity) this works out each
Resident's distance, direction and Travel mode, starts and ends their Journey (arrived,
dropped or cut), keeps their Estimated arrival from the travel-time services in order with
a rough estimate behind them, scores Certainty, and says when a travel time is due.

Every Resident on a Journey is asked about, each on their own gap: a fifth of the time to
their Estimated arrival, 2 to 30 minutes. A Journey is asked about at once on its start, and
early when the Travel mode changes or the rough estimate moves by more than the gap.
"""

import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any

from . import state
from .learning import JourneyRecord, Learned, learn
from .presence import House
from .travel import SERVICES, ServiceBudget

MIN_GAP = timedelta(minutes=2)
MAX_GAP = timedelta(minutes=30)
GAP_FRACTION = 5
WINDOW = timedelta(minutes=10)
SLACK = timedelta(
    seconds=10
)  # the engine runs once a minute: a gap that ends just after still counts
MOVED_KM = 0.05  # less than this along the window is not a direction
EARTH_KM = 6371.0


def polling_gap(time_to_arrival: timedelta) -> timedelta:
    """A fifth of the time to the Estimated arrival, from 2 to 30 minutes."""
    return max(MIN_GAP, min(MAX_GAP, time_to_arrival / GAP_FRACTION))


@dataclass(frozen=True)
class JourneySettings:
    """The limits, with their documented defaults."""

    start_certainty: int = 70
    stop_certainty: int = 40
    mode_kmh: tuple[float, float] = (7, 25)  # below the first Walking, below the second Cycling
    typical_kmh: dict[str, float] = field(
        default_factory=lambda: {"Walking": 5, "Cycling": 15, "Driving": 40}
    )
    dwell_minutes: dict[str, int] = field(
        default_factory=lambda: {"Walking": 15, "Cycling": 10, "Driving": 10}
    )
    services: tuple[str, ...] = SERVICES
    daily_cap: int = 250
    skip_minutes: int = 30
    rough_cap: int = 70
    learn_after: int = 20
    keep_journeys: int = 60
    dwell_floor: int = 5
    dwell_ceiling: int = 30


@dataclass(frozen=True)
class Reading:
    """A Resident this minute: in or out, and the phone's GPS (speed in m/s when it reports one).

    is_in also counts an unknown or out-of-date location as in. at_home is narrower: the
    location says home, or the phone is On the network. Only at_home ends a Journey as an
    arrival; a phone that merely goes stale mid-Journey turns the house Home, which cuts it.
    """

    is_in: bool
    at_home: bool
    lat: float | None = None
    lon: float | None = None
    speed: float | None = None


@dataclass(frozen=True)
class Ask:
    """A travel time to ask for: try the services in order until one answers."""

    name: str
    mode: str
    lat: float
    lon: float
    services: list[str]


@dataclass(frozen=True)
class JourneyView:
    """A Journey as the entities show it."""

    name: str
    mode: str
    km: float | None
    direction: str
    certainty: int
    service: str  # "google", "here", "waze" or "rough"
    estimated_arrival: datetime | None
    service_estimate: datetime | None  # before the learned bias


@dataclass(frozen=True)
class JourneyEnded:
    """A Journey that has just ended, for the event that says so."""

    name: str
    outcome: str  # "arrived", "dropped" or "cut"
    mode: str
    started: datetime
    ended: datetime
    error_minutes: float | None  # actual minus Estimated arrival; arrived only


@dataclass
class _Journey:
    t0: datetime
    ests: list[tuple[datetime, datetime, str]] = field(default_factory=list)
    cs: list[int] = field(default_factory=list)
    cs_at: datetime | None = None
    under_since: datetime | None = None
    under: float = 0.0
    cmax: int = 0
    raw: int = 0
    cert: int = 0
    est: datetime | None = None
    est_raw: datetime | None = None
    svc: str = "rough"


@dataclass
class _Track:
    samples: list[tuple[datetime, float]] = field(default_factory=list)
    spd: list[tuple[datetime, float]] = field(default_factory=list)
    seen: datetime | None = None
    is_in: bool = True
    dkm: float | None = None
    lat: float | None = None
    lon: float | None = None
    direction: str = "stationary"
    approach: float = 0.0  # 0..1, how steadily the distance fell
    mode: str | None = None
    mode_at: datetime | None = None
    journey: _Journey | None = None
    drop_at: datetime | None = None
    ask_at: datetime | None = None
    ask_mode: str | None = None
    ask_rough: datetime | None = None
    ask_gap: timedelta = MIN_GAP
    next_ask: datetime | None = None


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Straight-line distance between two (lat, lon) points."""
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dlat, dlon = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_KM * math.asin(math.sqrt(h))


class Journeys:
    """Every Resident's Journey, the record of past ones and what it taught."""

    def __init__(
        self,
        home: tuple[float, float],
        settings: JourneySettings | None = None,
        records: list[JourneyRecord] | None = None,
    ) -> None:
        self._home = home
        self._cfg = settings or JourneySettings()
        self.budget = ServiceBudget(
            self._cfg.services, self._cfg.daily_cap, timedelta(minutes=self._cfg.skip_minutes)
        )
        self.records: list[JourneyRecord] = list(records or [])[-self._cfg.keep_journeys :]
        self.learned: Learned = self._learn()
        self._tracks: dict[str, _Track] = {}
        self.ended: list[JourneyEnded] = []  # the Journeys the last update ended

    def dump(self) -> dict[str, Any]:
        """Everything to keep across a restart: Journeys, timers, the record and the budget."""
        return state.encode(
            {
                "tracks": {name: asdict(t) for name, t in self._tracks.items()},
                "records": [asdict(r) for r in self.records],
                "budget": self.budget.dump(),
            }
        )

    def load(self, saved: dict[str, Any]) -> None:
        """Take back what `dump` kept; the learning is worked out again from the record."""
        data = state.decode(saved)
        self._tracks = {}
        for name, raw in data.get("tracks", {}).items():
            journey = raw.pop("journey", None)
            track = _Track(**raw)
            track.journey = _Journey(**journey) if journey else None
            self._tracks[name] = track
        self.records = [JourneyRecord(**r) for r in data.get("records", [])][
            -self._cfg.keep_journeys :
        ]
        self.learned = self._learn()
        self.budget.load(data.get("budget", {}))

    def _learn(self) -> Learned:
        c = self._cfg
        return learn(self.records, c.learn_after, c.dwell_floor, c.dwell_ceiling)

    def reset(self) -> None:
        """Forget the record and what it taught."""
        self.records = []
        self.learned = self._learn()

    # --- what is shown ---

    def journey(self, name: str) -> JourneyView | None:
        """The Resident's Journey, or None when they are not on one."""
        t = self._tracks.get(name)
        if t is None or t.journey is None:
            return None
        j = t.journey
        return JourneyView(
            name=name,
            mode=t.mode or "Driving",
            km=t.dkm,
            direction=t.direction,
            certainty=j.cert,
            service=j.svc,
            estimated_arrival=j.est,
            service_estimate=j.est_raw,
        )

    # --- the engine ---

    def update(self, now: datetime, house: House, readings: dict[str, Reading]) -> list[Ask]:
        """Run for this minute: returns the travel times to ask for, one per Resident due."""
        asks: list[Ask] = []
        self.ended = []
        self.budget.release_pending()
        closed: list[JourneyRecord] = []
        for name, reading in readings.items():
            t = self._tracks.setdefault(name, _Track())
            if t.seen != now:
                self._measure(t, now, reading)
                t.seen = now
            close = self._journey(name, t, now, house, reading)
            if close:
                closed.append(close)
            elif (ask := self._ask(name, t, now)) is not None:
                asks.append(ask)
        if closed:
            self.records = [*self.records, *closed][-self._cfg.keep_journeys :]
            self.learned = self._learn()
        return asks

    def answer(self, name: str, service: str, seconds: int | None, now: datetime) -> None:
        """A service's answer to an ask (None when it failed): it counts against the cap either way."""
        self.budget.record(service, seconds is not None, now)
        t = self._tracks.get(name)
        if seconds is None or t is None or t.journey is None:
            return
        j = t.journey
        j.ests = [*j.ests, (now, now + timedelta(seconds=seconds), service)][-4:]
        self._score(name, t, now)
        if j.est is not None:
            t.ask_gap = polling_gap(j.est - now)
            t.next_ask = now + t.ask_gap

    # --- measuring ---

    def _measure(self, t: _Track, now: datetime, r: Reading) -> None:
        cfg = self._cfg
        t.is_in = r.is_in
        t.lat, t.lon = r.lat, r.lon
        t.dkm = None if r.lat is None or r.lon is None else distance_km(self._home, (r.lat, r.lon))
        t.samples = [s for s in t.samples if now - s[0] <= WINDOW]
        if t.dkm is not None and not r.is_in and (not t.samples or t.samples[-1][0] < now):
            t.samples = [*t.samples, (now, round(t.dkm, 3))][-15:]
        gps = r.speed * 3.6 if r.speed is not None and r.speed >= 0 else None
        elapsed = (t.samples[-1][0] - t.samples[0][0]).total_seconds() if len(t.samples) >= 2 else 0
        approach_kmh = (
            (t.samples[0][1] - t.samples[-1][1]) / elapsed * 3600 if elapsed >= 60 else None
        )
        kmh = gps if gps is not None else (abs(approach_kmh) if approach_kmh is not None else None)
        t.spd = [s for s in t.spd if now - s[0] <= WINDOW]
        if kmh is not None and kmh >= 1 and not r.is_in:
            t.spd = [*t.spd, (now, round(kmh, 1))][-15:]
        mean = sum(s[1] for s in t.spd) / len(t.spd) if t.spd else None
        walk, cycle = cfg.mode_kmh
        new = (
            None
            if mean is None
            else "Walking"
            if mean < walk
            else "Cycling"
            if mean < cycle
            else "Driving"
        )
        mode = new or t.mode or ("Driving" if t.dkm is not None and t.dkm > 5 else "Walking")
        if mode != t.mode or t.mode_at is None:
            t.mode_at = now
        t.mode = mode
        path = sum(abs(t.samples[i][1] - t.samples[i - 1][1]) for i in range(1, len(t.samples)))
        drop = t.samples[0][1] - t.samples[-1][1] if len(t.samples) >= 2 else 0.0
        t.direction = (
            "towards" if drop > MOVED_KM else "away_from" if drop < -MOVED_KM else "stationary"
        )
        t.approach = (
            0.0
            if t.direction == "away_from" or path < MOVED_KM
            else max(0.0, min(1.0, drop / path))
        )

    def _rough_seconds(self, t: _Track) -> float | None:
        if t.dkm is None:
            return None
        return t.dkm / self._cfg.typical_kmh.get(t.mode or "Driving", 40) * 3600

    # --- Journeys ---

    def _journey(
        self, name: str, t: _Track, now: datetime, house: House, r: Reading
    ) -> JourneyRecord | None:
        cfg = self._cfg
        if (
            t.journey is None
            and house == "away"
            and not r.is_in
            and t.direction == "towards"
            and (t.drop_at is None or now - t.drop_at >= WINDOW)
        ):
            t.journey = _Journey(t0=now)
            t.ask_at = t.ask_mode = t.ask_rough = t.next_ask = None
        j = t.journey
        if j is None:
            return None
        self._score(name, t, now)
        learned = self.learned if self.learned.ready else Learned()
        dwell = timedelta(
            minutes=learned.dwell.get(t.mode or "", cfg.dwell_minutes.get(t.mode or "", 10))
        )
        close = None
        if j.cert < cfg.stop_certainty:
            j.under_since = j.under_since or now
            if now - j.under_since >= dwell:
                close = "dropped"
        elif j.under_since is not None:
            j.under = max(j.under, round((now - j.under_since).total_seconds() / 60, 1))
            j.under_since = None
        if r.at_home:
            close = "arrived"
        elif house != "away" and close is None:
            close = "cut"
        if close is None:
            return None
        under = max(
            j.under, round((now - j.under_since).total_seconds() / 60, 1) if j.under_since else 0
        )
        arrived = close == "arrived"
        record = JourneyRecord(
            who=name,
            mode=t.mode or "Driving",
            out=close,
            err=round((now - j.est_raw).total_seconds() / 60, 1)
            if arrived and j.est_raw and j.ests
            else None,
            under=under if arrived else None,
            cs=j.cs,
        )
        shown_err = (
            round((now - j.est).total_seconds() / 60, 1) if arrived and j.est and j.ests else None
        )
        self.ended.append(JourneyEnded(name, close, record.mode, j.t0, now, shown_err))
        t.journey = None
        t.ask_at = t.ask_mode = t.ask_rough = t.next_ask = None
        if close == "dropped":
            t.drop_at = now
        return record

    def _score(self, name: str, t: _Track, now: datetime) -> None:
        """The Estimated arrival and Certainty. Certainty builds as the distance keeps falling, the
        Estimated arrival holds steady and the Travel mode stays the same; past Journeys correct it."""
        cfg = self._cfg
        j = t.journey
        assert j is not None
        mode = t.mode or "Driving"
        learned = self.learned if self.learned.ready else Learned()
        rough = self._rough_seconds(t)
        last = j.ests[-1] if j.ests else None
        est_raw = (
            last[1] if last else (now + timedelta(seconds=rough) if rough is not None else None)
        )
        bias = learned.bias.get((name, mode), 0.0)
        j.est_raw = est_raw
        j.est = est_raw + timedelta(minutes=bias) if est_raw is not None else None
        j.svc = last[2] if last else "rough"
        # How much later the Estimated arrival got, against the time between the two answers: up to
        # half a minute is noise; slipping by half the time that passed or more scores nothing.
        total = 0.0
        for prev, cur in zip(j.ests, j.ests[1:], strict=False):
            drift = (cur[1] - prev[1]).total_seconds() / 60
            gap = max(1.0, (cur[0] - prev[0]).total_seconds() / 60)
            total += max(0.0, min(1.0, 1 - max(0.0, drift - 0.5) / (0.5 * gap)))
        pairs = len(j.ests) - 1
        s = total / pairs if pairs > 0 else (0.5 if j.ests else 0.0)
        m = 1 if (t.mode_at and now - t.mode_at >= WINDOW) or now - j.t0 < WINDOW else 0.5
        build = min(1.0, (now - j.t0) / WINDOW)
        raw = round(100 * (0.4 * t.approach + 0.4 * s + 0.2 * m) * (0.5 + 0.5 * build))
        arrived, count = learned.calib.get(min(4, raw // 20), (0, 0))
        cert = (arrived * 100 + 5 * raw) / (count + 5) if count > 0 else raw
        if j.svc == "rough":
            cert = min(cert, cfg.rough_cap)
        j.raw, j.cert = raw, round(cert)
        j.cmax = max(j.cmax, j.cert)
        if j.cs_at is None or now - j.cs_at >= timedelta(minutes=5):
            j.cs = [*j.cs, raw][-12:]
            j.cs_at = now

    # --- asking ---

    def _ask(self, name: str, t: _Track, now: datetime) -> Ask | None:
        j = t.journey
        rough = self._rough_seconds(t)
        if j is None or rough is None or t.lat is None or t.lon is None:
            return None
        mode = t.mode or "Driving"
        rough_est = now + timedelta(seconds=rough)
        due = (
            t.ask_at is None
            or t.next_ask is None
            or now >= t.next_ask - SLACK
            or mode != t.ask_mode
            or (t.ask_rough is not None and abs(rough_est - t.ask_rough) > t.ask_gap)
        )
        if not due:
            return None
        t.ask_at, t.ask_mode, t.ask_rough = now, mode, rough_est
        t.ask_gap = polling_gap((j.est or rough_est) - now)
        t.next_ask = now + t.ask_gap
        allowed = self.budget.allowed(now, mode)
        if allowed:
            self.budget.reserve(
                allowed[0], now
            )  # the first one is the one asked; keeps the cap hard
            return Ask(name, mode, t.lat, t.lon, allowed)
        # No service to ask: the rough estimate counts as this ask's answer.
        j.ests = [*j.ests, (now, rough_est, "rough")][-4:]
        self._score(name, t, now)
        return None


__all__ = [
    "Ask",
    "JourneyEnded",
    "JourneySettings",
    "JourneyView",
    "Journeys",
    "Reading",
    "distance_km",
    "polling_gap",
]
