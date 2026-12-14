"""Journeys, Travel mode, Estimated arrival and Certainty from made-up GPS tracks, minute by minute.

Plain-Python logic, no Home Assistant. Residents drive, cycle or walk straight home along a meridian
from a phone that reports its GPS; the harness answers each travel-time ask the way a service would.
"""

import json
from datetime import datetime, timedelta

import pytest

from custom_components.presence_arrival.logic.journeys import (
    Ask,
    Journeys,
    JourneySettings,
    Reading,
    polling_gap,
)
from custom_components.presence_arrival.logic.learning import JourneyRecord

HOME = (51.0, 0.2)
KM_PER_DEGREE = 111.195  # of latitude, on the 6371 km sphere the distances are measured on
T0 = datetime(2026, 12, 7, 8, 0)
SPEED = {"Walking": 5, "Cycling": 15, "Driving": 40}


def at(km: float, kmh: float | None = None) -> Reading:
    """A phone km north of home, optionally reporting its GPS speed."""
    return Reading(
        is_in=False,
        at_home=False,
        lat=HOME[0] + km / KM_PER_DEGREE,
        lon=HOME[1],
        speed=None if kmh is None else abs(kmh) / 3.6,
    )


IN = Reading(is_in=True, at_home=True, lat=HOME[0], lon=HOME[1])


class Street:
    """Residents on made-up tracks; each minute the engine runs and the asks are answered."""

    def __init__(self, *, journeys: Journeys | None = None, answer: str | None = "google") -> None:
        self.j = journeys or Journeys(HOME)
        self.now = T0
        self.house = "away"
        self.answer = answer  # the service that answers; None when every service fails
        self.fixed_seconds: int | None = None  # answer this long whatever the distance
        self.km: dict[str, float] = {}
        self.kmh: dict[str, float | None] = {}
        self.here: set[str] = set()
        self.asks: list[tuple[datetime, Ask]] = []

    def put(self, name: str, km: float, kmh: float | None = None) -> None:
        self.km[name], self.kmh[name] = km, kmh
        self.here.discard(name)

    def drive(self, name: str, km: float, kmh: float) -> None:
        self.put(name, km, kmh)

    def tick(self, minutes: int = 1) -> None:
        for _ in range(minutes):
            self.now += timedelta(minutes=1)
            for name, v in self.kmh.items():
                if name not in self.here and v:
                    self.km[name] = max(0.0, self.km[name] - v / 60)
                    if self.km[name] <= 0.05:
                        self.here.add(name)
            self.step()

    def step(self) -> None:
        readings = {n: IN if n in self.here else at(self.km[n], self.kmh[n]) for n in self.km}
        for ask in self.j.update(self.now, self.house, readings):
            self.asks.append((self.now, ask))
            self.reply(ask)

    def reply(self, ask: Ask) -> None:
        for service in ask.services:
            ok = service == self.answer
            seconds = None
            if ok:
                seconds = self.fixed_seconds or round(self.km[ask.name] / SPEED[ask.mode] * 3600)
            self.j.answer(ask.name, service, seconds, self.now)
            if ok:
                return

    def journey(self, name: str):
        return self.j.journey(name)

    def last(self, name: str) -> JourneyRecord:
        return [r for r in self.j.records if r.who == name][-1]


def test_a_Journey_starts_when_a_Resident_heads_home_while_the_house_is_Away() -> None:
    s = Street()
    s.drive("Alex", 30, 40)
    s.tick(2)
    assert s.journey("Alex") is not None


def test_no_Journey_while_the_house_is_Home() -> None:
    s = Street()
    s.house = "home"
    s.drive("Alex", 30, 40)
    s.tick(5)
    assert s.journey("Alex") is None


def test_no_Journey_for_a_Resident_heading_away() -> None:
    s = Street()
    s.drive("Alex", 30, -40)
    s.tick(5)
    assert s.journey("Alex") is None


def test_a_Journey_is_asked_about_at_once_on_its_start() -> None:
    s = Street()
    s.drive("Alex", 30, 40)
    s.tick(2)
    when, ask = s.asks[0]
    assert when == T0 + timedelta(minutes=2)  # the first minute with two fixes, so a direction
    assert ask.name == "Alex" and ask.mode == "Driving"
    assert ask.services == ["google", "here", "waze"]
    assert ask.lat == pytest.approx(HOME[0] + 28.67 / KM_PER_DEGREE, abs=1e-3)


def test_distance_and_direction_come_from_the_GPS_and_the_home_zone() -> None:
    s = Street()
    s.drive("Alex", 30, 40)
    s.tick(2)
    view = s.journey("Alex")
    assert view.km == pytest.approx(28.67, abs=0.05)  # 30 km less two minutes at 40 km/h
    assert view.direction == "towards"


def test_travel_mode_from_GPS_speed() -> None:
    for kmh, mode in [(5, "Walking"), (15, "Cycling"), (40, "Driving")]:
        s = Street()
        s.drive("X", 20, kmh)
        s.tick(3)
        assert s.journey("X").mode == mode, kmh


def test_travel_mode_from_the_approach_when_the_GPS_gives_no_speed() -> None:
    journeys = Journeys(HOME)
    km = 20.0
    for minute in range(1, 6):  # the phone reports positions but no speed
        km -= 40 / 60
        journeys.update(T0 + timedelta(minutes=minute), "away", {"X": at(km)})
    assert journeys.journey("X").mode == "Driving"


def test_a_drive_home_arrives_close_to_the_Estimated_arrival() -> None:
    s = Street()
    s.drive("Alex", 30, 40)  # 45 minutes
    s.tick(60)
    rec = s.last("Alex")
    assert rec.out == "arrived" and rec.mode == "Driving"
    assert rec.err is not None and abs(rec.err) <= 2
    assert s.journey("Alex") is None


def test_walking_home_is_never_asked_of_Waze() -> None:
    s = Street()
    s.drive("Sam", 2, 5)
    s.tick(40)
    assert s.last("Sam").mode == "Walking"
    assert all(ask.services == ["google", "here"] for _, ask in s.asks)


def test_Certainty_builds_as_the_Journey_goes_on() -> None:
    s = Street()
    s.drive("Alex", 60, 40)
    s.tick(2)
    early = s.journey("Alex").certainty
    s.tick(12)
    late = s.journey("Alex").certainty
    assert early <= 40 < 70 <= late


def test_the_service_in_use_and_the_Estimated_arrival_are_shown() -> None:
    s = Street(answer="here")
    s.drive("Alex", 30, 40)
    s.tick(3)
    view = s.journey("Alex")
    assert view.service == "here"
    # asked at minute 2, 28.67 km out: 43 minutes at 40 km/h
    assert abs(view.estimated_arrival - (T0 + timedelta(minutes=45))) < timedelta(minutes=1)


def test_a_drive_past_is_dropped() -> None:
    s = Street()
    s.drive("Alex", 30, 40)
    s.tick(25)
    assert s.journey("Alex").certainty >= 70
    s.kmh["Alex"] = -40  # turns and drives away
    s.tick(30)
    assert s.last("Alex").out == "dropped"
    assert s.journey("Alex") is None


def test_a_Journey_is_cut_when_the_house_is_Home_again() -> None:
    s = Street()
    s.drive("Alex", 30, 40)
    s.tick(5)
    s.house = "home"  # somebody else got in
    s.tick(1)
    assert s.last("Alex").out == "cut"


# --- travel-time services ---


def test_a_failing_service_is_skipped_for_30_minutes() -> None:
    s = Street(answer="here")
    s.fixed_seconds = 600  # 10 minutes to arrival, so an ask every 2 minutes
    s.drive("Alex", 100, 40)
    s.tick(40)
    first = s.asks[0][0]
    assert s.asks[0][1].services == ["google", "here", "waze"]  # google failed at `first`
    between = [a for t, a in s.asks[1:] if t < first + timedelta(minutes=30)]
    assert len(between) >= 10
    assert all(a.services == ["here", "waze"] for a in between)
    again = next(a for t, a in s.asks if t >= first + timedelta(minutes=30))
    assert again.services[0] == "google"


def test_when_every_service_fails_the_rough_estimate_caps_Certainty() -> None:
    s = Street(answer=None)
    s.drive("Alex", 30, 40)
    s.tick(20)
    view = s.journey("Alex")
    assert view.service == "rough"
    assert view.certainty <= 70
    # every service fails, so the rough estimate answers: 30 km at 40 km/h from 08:00 is 08:45
    assert abs(view.estimated_arrival - datetime(2026, 12, 7, 8, 45)) < timedelta(minutes=1)
    s.tick(40)
    assert s.last("Alex").out == "arrived"


def test_a_service_over_its_daily_cap_is_not_asked() -> None:
    journeys = Journeys(HOME)
    for _ in range(250):
        journeys.budget.record("google", True, T0)
    s = Street(journeys=journeys)
    s.drive("Alex", 30, 40)
    s.tick(3)
    assert all(a.services == ["here", "waze"] for _, a in s.asks)


def test_two_Residents_starting_together_at_cap_minus_one_share_the_last_google_ask() -> None:
    journeys = Journeys(HOME)
    for _ in range(249):
        journeys.budget.record("google", True, T0)
    s = Street(journeys=journeys)
    s.drive("Sam", 8, 40)
    s.drive("Alex", 8, 40)
    s.tick(2)
    first = [a for t, a in s.asks if t == T0 + timedelta(minutes=2)]
    assert len(first) == 2
    assert sum("google" in a.services for a in first) == 1
    assert journeys.budget.asked_today("google", s.now) <= 250


def test_the_caps_start_again_on_a_new_day() -> None:
    journeys = Journeys(HOME)
    for _ in range(250):
        journeys.budget.record("google", True, T0)
    s = Street(journeys=journeys)
    s.now = T0 + timedelta(days=1)
    s.drive("Alex", 30, 40)
    s.tick(3)
    assert s.asks[0][1].services[0] == "google"


# --- who is asked about, and how often ---


def test_every_Resident_on_a_Journey_is_asked_on_their_own_gap() -> None:
    """Sam walking 2 km (24 min) and Alex driving 8 km (12 min) are both asked, each on their own gap."""
    s = Street()
    s.drive("Sam", 2, 5)
    s.drive("Alex", 8, 40)
    s.fixed_seconds = None
    s.tick(25)
    sam = [t for t, a in s.asks if a.name == "Sam"]
    alex = [t for t, a in s.asks if a.name == "Alex"]
    assert sam and alex
    first = T0 + timedelta(minutes=2)
    assert sam[0] == alex[0] == first  # both at once on their start
    # At the first ask Alex has 10 minutes to arrival and Sam 22: their gaps are 2 and 4.4 minutes,
    # and the engine runs once a minute.
    assert alex[1] - alex[0] == timedelta(minutes=2)
    assert sam[1] - sam[0] == timedelta(minutes=5)
    cutoff = T0 + timedelta(minutes=10)  # Alex is nearly in, so asked about more often
    assert len([t for t in alex if t <= cutoff]) > len([t for t in sam if t <= cutoff])


def test_the_gap_is_a_fifth_of_the_time_to_arrival_between_2_and_30_minutes() -> None:
    assert polling_gap(timedelta(minutes=10)) == timedelta(minutes=2)
    assert polling_gap(timedelta(minutes=30)) == timedelta(minutes=6)
    assert polling_gap(timedelta(hours=1)) == timedelta(minutes=12)
    assert polling_gap(timedelta(hours=2, minutes=30)) == timedelta(minutes=30)
    assert polling_gap(timedelta(minutes=3)) == timedelta(minutes=2)
    assert polling_gap(timedelta(hours=8)) == timedelta(minutes=30)
    assert polling_gap(timedelta(minutes=-4)) == timedelta(minutes=2)


@pytest.mark.parametrize(
    ("minutes_to_arrival", "gap_minutes"), [(10, 2), (30, 6), (60, 12), (150, 30)]
)
def test_the_next_ask_comes_one_gap_after_the_last(
    minutes_to_arrival: int, gap_minutes: int
) -> None:
    s = Street()
    s.fixed_seconds = minutes_to_arrival * 60  # the service says this, every time
    s.drive("Alex", 100, 40)
    s.tick(minutes_to_arrival + 5)
    times = [t for t, _ in s.asks]
    assert times[1] - times[0] == timedelta(minutes=gap_minutes)


def test_an_early_ask_when_the_Travel_mode_changes() -> None:
    s = Street()
    s.fixed_seconds = 150 * 60  # a 30 min gap
    s.drive("Alex", 100, 40)
    s.tick(2)
    assert [a.mode for _, a in s.asks] == ["Driving"]
    s.kmh["Alex"] = 3  # stops and walks the rest
    s.tick(12)
    times = [t for t, _ in s.asks]
    assert len(s.asks) >= 2
    assert s.asks[1][1].mode != "Driving"
    assert times[1] - times[0] < timedelta(minutes=30)


def test_an_early_ask_when_the_rough_estimate_moves_by_more_than_the_gap() -> None:
    s = Street()
    s.fixed_seconds = 150 * 60  # a 30 min gap, whatever the road
    s.drive("Alex", 100, 120)  # far faster than the 40 km/h a car usually does
    s.tick(20)
    times = [t for t, _ in s.asks]
    # The rough arrival comes 2 min earlier for every minute that passes: 30 min moved after 16 min.
    assert times[1] - times[0] < timedelta(minutes=30)
    s2 = Street()
    s2.fixed_seconds = 150 * 60
    s2.drive("Alex", 100, 40)  # the usual speed: the rough estimate holds still
    s2.tick(20)
    assert len(s2.asks) == 1


# --- learning ---


def _arrived(err: float) -> JourneyRecord:
    return JourneyRecord("Alex", "Driving", "arrived", err, 2, [50])


def test_learning_shifts_the_Estimated_arrival_after_20_Journeys() -> None:
    journeys = Journeys(HOME, records=[_arrived(10)] * 20)
    s = Street(journeys=journeys)
    s.drive("Alex", 30, 40)
    s.tick(6)
    view = s.journey("Alex")
    assert view.estimated_arrival - view.service_estimate == timedelta(minutes=10)


def test_nothing_is_learned_before_20_Journeys() -> None:
    journeys = Journeys(HOME, records=[_arrived(10)] * 19)
    s = Street(journeys=journeys)
    s.drive("Alex", 30, 40)
    s.tick(6)
    view = s.journey("Alex")
    assert view.estimated_arrival == view.service_estimate


def test_a_finished_Journey_joins_the_record_and_only_the_last_60_are_kept() -> None:
    journeys = Journeys(HOME, records=[_arrived(1)] * 60)
    s = Street(journeys=journeys)
    s.drive("Alex", 5, 40)
    s.tick(15)
    assert len(journeys.records) == 60
    assert journeys.records[-1].who == "Alex" and journeys.records[-1].out == "arrived"
    assert journeys.learned.n == 60


def test_resetting_the_learning_clears_the_record() -> None:
    journeys = Journeys(HOME, records=[_arrived(10)] * 20)
    journeys.reset()
    assert journeys.records == [] and not journeys.learned.ready


def test_settings_default_to_the_documented_limits() -> None:
    cfg = JourneySettings()
    assert (cfg.start_certainty, cfg.stop_certainty, cfg.rough_cap) == (70, 40, 70)
    assert (cfg.learn_after, cfg.keep_journeys, cfg.daily_cap) == (20, 60, 250)


def test_a_phone_going_stale_mid_Journey_cuts_it_rather_than_arriving() -> None:
    s = Street()
    s.drive("Alex", 30, 40)
    s.tick(5)
    assert s.journey("Alex") is not None
    # the location goes out of date 25 km out: counted as in, so the house turns Home, but not at home
    stale = Reading(is_in=True, at_home=False, lat=HOME[0] + 25 / KM_PER_DEGREE, lon=HOME[1])
    s.now += timedelta(minutes=1)
    s.j.update(s.now, "home", {"Alex": stale})
    assert s.journey("Alex") is None
    assert s.last("Alex").out == "cut"


def test_a_Journey_survives_being_dumped_and_loaded() -> None:
    s = Street()
    s.drive("Alex", 30, 40)
    s.tick(6)
    saved = json.loads(json.dumps(s.j.dump()))  # through JSON, as storage does

    again = Street(journeys=Journeys(HOME))
    again.j.load(saved)
    again.now = s.now
    assert again.journey("Alex") == s.journey("Alex")
    assert again.j.dump() == s.j.dump()
    # The timers kept: both ask at the same minute from here on.
    s.drive("Alex", s.km["Alex"], 40)
    again.drive("Alex", s.km["Alex"], 40)
    s.tick(20)
    again.tick(20)
    assert [w for w, _ in again.asks] == [w for w, _ in s.asks if w > T0 + timedelta(minutes=6)]


def test_the_learning_survives_being_dumped_and_loaded() -> None:
    records = [JourneyRecord("Alex", "Driving", "arrived", 1.0, 3.0, [50, 60]) for _ in range(25)]
    j = Journeys(HOME, records=records)
    again = Journeys(HOME)
    again.load(json.loads(json.dumps(j.dump())))
    assert again.records == j.records and again.learned == j.learned and again.learned.ready


def test_a_Journey_that_ends_is_reported_with_its_outcome_and_times() -> None:
    s = Street()
    s.drive("Alex", 10, 40)
    ended = []
    for _ in range(30):
        s.tick()
        ended += s.j.ended
    (only,) = ended
    assert only.name == "Alex" and only.outcome == "arrived" and only.mode == "Driving"
    assert only.started < only.ended
    # Asked at 08:02 from 8.667 km at 40 km/h: 13 minutes, so an Estimated arrival of 08:15, and
    # Alex is in at 08:15 (0.667 km a minute): no error, with no learning yet to shift it.
    assert only.started == T0 + timedelta(minutes=2)
    assert only.ended == T0 + timedelta(minutes=15)
    assert only.error_minutes == 0.0
