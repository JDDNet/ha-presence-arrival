"""Who is in, and the house's Home or Away: plain-Python logic, no Home Assistant."""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from custom_components.presence_arrival.logic.presence import (
    Client,
    HouseTracker,
    Location,
    Resident,
    match_phone,
    on_network,
    resident_is_in,
)

NOW = datetime(2026, 12, 13, 12, 0)
FIXTURE = Path(__file__).parent / "fixtures" / "probe_log_2026-12-13.json"

A = Resident("A", mac="02:00:5e:00:53:01", hostname="phone-a")


def loc(state: str, age_min: int = 1) -> Location:
    return Location(state, NOW - timedelta(minutes=age_min))


# --- who is in (ADR 0016) ---


def test_on_the_network_is_in_at_once_whatever_location_says() -> None:
    assert resident_is_in(True, loc("not_home"), NOW)


def test_off_network_and_location_out_is_out() -> None:
    assert not resident_is_in(False, loc("not_home"), NOW)


def test_off_network_and_location_home_is_in() -> None:
    assert resident_is_in(False, loc("home"), NOW)


def test_unknown_location_counts_as_in() -> None:
    assert resident_is_in(False, loc("unknown"), NOW)
    assert resident_is_in(False, None, NOW)


def test_out_of_date_location_counts_as_in() -> None:
    assert not resident_is_in(False, loc("not_home", age_min=116), NOW)
    assert not resident_is_in(False, loc("not_home", age_min=120), NOW)
    assert resident_is_in(False, loc("not_home", age_min=121), NOW)
    assert resident_is_in(False, Location("not_home", None), NOW)


def test_network_unavailable_falls_back_to_location_alone() -> None:
    assert not resident_is_in(None, loc("not_home"), NOW)
    assert resident_is_in(None, loc("home"), NOW)
    assert resident_is_in(None, None, NOW)


# --- On the network, and phone matching ---


def test_mac_match_comes_first() -> None:
    clients = [Client("02:00:5E:00:53:01", "other-name"), Client("02:00:5e:00:53:99", "phone-a")]
    match = match_phone(A, clients)
    assert match.on_network
    assert match.mac == "02:00:5e:00:53:01"


def test_hostname_match_updates_the_stored_mac() -> None:
    match = match_phone(A, [Client("02:00:5e:00:53:77", "Phone-A")])
    assert match.on_network
    assert match.mac == "02:00:5e:00:53:77"


def test_hostname_matching_more_than_one_client_does_not_count() -> None:
    match = match_phone(
        A, [Client("02:00:5e:00:53:77", "phone-a"), Client("02:00:5e:00:53:78", "phone-a")]
    )
    assert not match.on_network
    assert match.mac == A.mac


def test_no_match_keeps_the_stored_mac() -> None:
    match = match_phone(A, [Client("02:00:5e:00:53:55", "tv")])
    assert not match.on_network
    assert match.mac == A.mac


def test_omada_answering_is_used_alone() -> None:
    assert on_network(A, omada=[], arp=[Client(A.mac, None)]) is False


def test_omada_down_falls_back_to_arp() -> None:
    assert on_network(A, omada=None, arp=[Client(A.mac, None)]) is True


def test_both_sources_down_is_unavailable() -> None:
    assert on_network(A, omada=None, arp=None) is None


# --- the house's Home or Away ---


def test_away_only_after_the_minutes_before_away() -> None:
    tracker = HouseTracker(minutes_before_away=10)
    assert tracker.update(NOW, [False, False]).house == "home"
    assert tracker.update(NOW + timedelta(minutes=9), [False, False]).house == "home"
    assert tracker.update(NOW + timedelta(minutes=10), [False, False]).house == "away"


def test_one_resident_in_keeps_the_house_home_and_restarts_the_clock() -> None:
    tracker = HouseTracker(minutes_before_away=10)
    tracker.update(NOW, [False, False])
    tracker.update(NOW + timedelta(minutes=8), [True, False])
    assert tracker.update(NOW + timedelta(minutes=12), [False, False]).house == "home"
    assert tracker.update(NOW + timedelta(minutes=22), [False, False]).house == "away"


def test_arrival_makes_the_house_home_at_once() -> None:
    tracker = HouseTracker(minutes_before_away=5)
    tracker.update(NOW, [False])
    assert tracker.update(NOW + timedelta(minutes=5), [False]).house == "away"
    assert tracker.update(NOW + timedelta(minutes=6), [True]).house == "home"


def test_presence_override_forces_the_house() -> None:
    tracker = HouseTracker(minutes_before_away=5)
    assert tracker.update(NOW, [True], override="away").house == "away"
    assert tracker.update(NOW, [False], override="home").house == "home"
    assert tracker.update(NOW + timedelta(minutes=1), [True], override="auto").house == "home"


def test_dry_run_decides_but_does_not_apply() -> None:
    tracker = HouseTracker(minutes_before_away=0)
    live = tracker.update(NOW, [False])
    dry = tracker.update(NOW, [False], dry_run=True)
    assert live.house == dry.house == "away"
    assert live.apply and not dry.apply


# --- the probe-log replay ---


def _clients(rows: list[dict] | None) -> list[Client] | None:
    return None if rows is None else [Client(r["mac"], r["hostname"]) for r in rows]


def _replay() -> tuple[list[str], list[str], list[bool | None]]:
    log = json.loads(FIXTURE.read_text())
    residents = [Resident(r["name"], r["mac"], r["hostname"]) for r in log["residents"]]
    tracker = HouseTracker(minutes_before_away=10)
    states: list[str] = []
    notes: list[str] = []
    seen: list[bool | None] = []
    for seg in log["segments"]:
        start = datetime.strptime(seg["from"], "%H:%M").replace(year=2026, month=12, day=13)
        end = datetime.strptime(seg["to"], "%H:%M").replace(year=2026, month=12, day=13)
        now = start
        while now < end:
            location = Location(
                seg["location"]["state"], now - timedelta(minutes=seg["location"]["age_minutes"])
            )
            net = [
                on_network(r, _clients(seg["omada"]), _clients(seg["arp"])) for r in residents
            ]
            seen.append(net[0])
            ins = [resident_is_in(n, location, now) for n in net]
            states.append(tracker.update(now, ins).house)
            notes.append(seg["note"])
            now += timedelta(minutes=1)
    return states, notes, seen


def test_a_named_zone_counts_as_out() -> None:
    assert not resident_is_in(False, loc("Work"), NOW)


def test_replay_is_never_away_during_the_outages_and_the_drop() -> None:
    states, _, _ = _replay()
    assert len(states) == 16 * 60
    assert set(states) == {"home"}


def test_replay_covers_the_omada_outage_the_double_outage_and_the_8_minute_drop() -> None:
    _, notes, _ = _replay()
    assert notes.count("Omada controller down; ARP still sees the phones") == 45
    assert sum("both unavailable" in n for n in notes) == 30
    assert sum("8-minute drop" in n for n in notes) == 8
    assert sum("for 73 minutes" in n for n in notes) == 73
    assert sum("for 120 minutes" in n for n in notes) == 120


def test_replay_on_the_network_follows_omada_then_arp_then_unknown() -> None:
    _, notes, seen = _replay()

    def during(text: str) -> list[bool | None]:
        return [v for v, n in zip(seen, notes) if text in n]

    assert during("Omada controller down") == [True] * 45
    assert during("both unavailable") == [None] * 30
    assert during("8-minute drop") == [False] * 8
    assert during("for 73 minutes") == [False] * 73
    assert during("for 120 minutes") == [False] * 120


def test_fixture_holds_no_real_mac_ip_hostname_or_coordinate() -> None:
    text = FIXTURE.read_text()
    macs = set(re.findall(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", text, re.I))
    assert macs and all(m.lower().startswith("02:00:5e:00:53:") for m in macs)
    ips = set(re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text))
    assert ips and all(ip.startswith("192.0.2.") for ip in ips)
    hostnames = {r["hostname"] for r in json.loads(text)["residents"]}
    assert hostnames <= {"phone-a", "phone-b"}
    assert not re.search(r"\blat(itude)?\b|\blon(gitude)?\b|-?\d+\.\d{4,}", text, re.I)
