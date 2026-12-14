"""Journeys, events, storage and reloads, driven through Home Assistant with a made-up drive home."""

from datetime import UTC, timedelta
from types import SimpleNamespace

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.presence_arrival.const import (
    DOMAIN,
    EVENT_ARRIVAL,
    EVENT_JOURNEY_ENDED,
    SUBENTRY_RESIDENT,
)

from . import HOME_LAT, HOME_LON, setup_integration
from .conftest import resident

KM_PER_DEGREE = 111.195
ALEX = "device_tracker.alex_phone"
SAM = "device_tracker.sam_phone"


class Drive:
    """Alex drives home along a meridian at 40 km/h, minute by minute; Sam is out already."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory, km: float) -> None:
        self.hass, self.freezer, self.km = hass, freezer, km

    def position(self) -> None:
        self.hass.states.async_set(
            ALEX,
            "not_home",
            {
                "latitude": HOME_LAT + self.km / KM_PER_DEGREE,
                "longitude": HOME_LON,
                "speed": 11.1,
            },
        )
        self.hass.states.async_set(SAM, "not_home")

    async def minutes(self, count: int) -> None:
        for _ in range(count):
            self.km -= 40 / 60
            self.position()
            self.freezer.tick(timedelta(minutes=1))
            async_fire_time_changed(self.hass)
            await self.hass.async_block_till_done()


async def heading_home(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    entry: MockConfigEntry,
    mock_world: SimpleNamespace,
) -> Drive:
    """Set up, and drive until Alex is on a Journey."""
    drive = Drive(hass, freezer, 40)
    drive.position()
    await setup_integration(hass, entry)
    await drive.minutes(14)
    assert hass.states.get("sensor.alex_whereabouts").state == "heading_home"
    return drive


async def test_a_Resident_heading_home_gets_an_Estimated_arrival_and_Certainty(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_world: SimpleNamespace,
    mock_config_entry: MockConfigEntry,
) -> None:
    """On a Journey the arrival, Certainty and Travel mode show; the service that answered too."""
    started = freezer().replace(microsecond=0)
    await heading_home(hass, freezer, mock_config_entry, mock_world)
    assert hass.states.get("binary_sensor.house_occupied").state == "off"
    arrival = hass.states.get("sensor.alex_estimated_arrival")
    # The one ask is made 10 minutes into the drive, and the mock answers 1800 s: 40 minutes in.
    assert arrival.state == (started + timedelta(minutes=40)).replace(tzinfo=UTC).isoformat()
    # Certainty after 14 minutes of steady approach at one estimate, worked out by the scoring rules
    assert hass.states.get("sensor.alex_certainty").state == "56"
    assert arrival.attributes["service"] == "google"
    assert hass.states.get("sensor.alex_travel_mode").state == "driving"
    assert hass.states.get("sensor.house_google_requests_today").state == "1"
    assert hass.states.get("sensor.alex_whereabouts").state == "heading_home"


async def test_a_restart_in_the_middle_of_a_Journey_keeps_it_its_timers_and_the_learning(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_world: SimpleNamespace,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Unloading and setting up again, as a restart does, finds the Journey, timers and learning."""
    drive = await heading_home(hass, freezer, mock_config_entry, mock_world)
    coordinator = mock_config_entry.runtime_data
    learned = [
        {
            "who": "someone",
            "mode": "Driving",
            "out": "arrived",
            "err": 1.0,
            "under": 2.0,
            "cs": [50],
        }
        for _ in range(25)
    ]
    coordinator.journeys.load({**coordinator.journeys.dump(), "records": learned})
    await coordinator.async_refresh()
    states = {
        entity_id: hass.states.get(entity_id)
        for entity_id in (
            "sensor.alex_whereabouts",
            "sensor.alex_estimated_arrival",
            "sensor.alex_certainty",
            "sensor.alex_travel_mode",
            "sensor.house_journeys_recorded",
        )
    }
    assert states["sensor.house_journeys_recorded"].state == "25"
    (alex,) = [
        t for name, t in coordinator.journeys.dump()["tracks"].items() if t["journey"] is not None
    ]

    # A restart: nothing but the integration's storage survives.
    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED
    assert f"{DOMAIN}.{mock_config_entry.entry_id}" in mock_world.storage
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    again = mock_config_entry.runtime_data
    assert again is not coordinator
    (kept,) = [t for t in again.journeys.dump()["tracks"].values() if t["journey"] is not None]
    for timer in ("next_ask", "ask_at", "ask_gap", "ask_mode"):
        assert kept[timer] == alex[timer]
    assert kept["journey"]["t0"] == alex["journey"]["t0"]
    assert kept["journey"]["ests"] == alex["journey"]["ests"]
    assert again.journeys.learned.ready and len(again.journeys.records) == 25
    for entity_id, before in states.items():
        assert hass.states.get(entity_id).state == before.state, entity_id

    # And the Journey carries on: it ends as an arrival, once Alex is home.
    ended = async_capture_events(hass, EVENT_JOURNEY_ENDED)
    drive.km = 0
    hass.states.async_set(ALEX, "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [e.data["outcome"] for e in ended] == ["arrived"]


async def test_an_Arrival_and_the_end_of_a_Journey_are_events_without_places(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_world: SimpleNamespace,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Alex arriving fires both events, naming Alex and never a coordinate, MAC or hostname."""
    await heading_home(hass, freezer, mock_config_entry, mock_world)
    arrivals = async_capture_events(hass, EVENT_ARRIVAL)
    ended = async_capture_events(hass, EVENT_JOURNEY_ENDED)

    hass.states.async_set(ALEX, "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    (arrival,) = arrivals
    assert arrival.data["resident"] == "Alex" and "at" in arrival.data
    assert set(arrival.data) == {"resident", "at"}
    (event,) = ended
    assert set(event.data) == {
        "resident",
        "outcome",
        "started",
        "ended",
        "travel_mode",
        "error_minutes",
    }
    assert event.data["resident"] == "Alex"
    assert event.data["outcome"] == "arrived"
    assert event.data["travel_mode"] == "Driving"
    # Arrived 15 minutes into the drive, for an Estimated arrival 40 minutes in: 25 early.
    assert event.data["error_minutes"] == -25.0
    assert hass.states.get("sensor.alex_whereabouts").state == "home"
    assert hass.states.get("binary_sensor.house_occupied").state == "on"


async def test_adding_a_Resident_reloads_the_entry_and_loses_nothing(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_world: SimpleNamespace,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """The Journey in progress, the timers and the learning are all there after the reload."""
    await heading_home(hass, freezer, mock_config_entry, mock_world)
    coordinator = mock_config_entry.runtime_data
    before = hass.states.get("sensor.alex_estimated_arrival").state
    (alex,) = [t for t in coordinator.journeys.dump()["tracks"].values() if t["journey"]]

    spec = resident("kim", "Kim")
    hass.states.async_set("device_tracker.kim_phone", "not_home")  # out too: no one is home
    hass.config_entries.async_add_subentry(
        mock_config_entry,
        ConfigSubentry(
            data=spec["data"],
            subentry_type=SUBENTRY_RESIDENT,
            title=spec["title"],
            unique_id=spec["unique_id"],
        ),
    )
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert mock_config_entry.runtime_data is not coordinator  # reloaded
    assert hass.states.get("sensor.kim_whereabouts") is not None
    assert hass.states.get("sensor.alex_whereabouts").state == "heading_home"
    assert hass.states.get("sensor.alex_estimated_arrival").state == before
    (kept,) = [
        t for t in mock_config_entry.runtime_data.journeys.dump()["tracks"].values() if t["journey"]
    ]
    assert kept["next_ask"] == alex["next_ask"] and kept["journey"]["t0"] == alex["journey"]["t0"]


async def test_removing_a_Resident_reloads_the_entry_and_keeps_the_others(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_world: SimpleNamespace,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Sam's entities go; Alex's Journey stays."""
    await heading_home(hass, freezer, mock_config_entry, mock_world)
    (sam,) = [s for s in mock_config_entry.subentries.values() if s.title == "Sam"]
    hass.config_entries.async_remove_subentry(mock_config_entry, sam.subentry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert entity_registry.async_get("sensor.sam_whereabouts") is None
    assert hass.states.get("sensor.alex_whereabouts").state == "heading_home"


async def test_changing_an_option_does_not_reload(
    hass: HomeAssistant,
    mock_world: SimpleNamespace,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The dry run switch and the override change options only: the engine goes on."""
    await setup_integration(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.house_dry_run"}, blocking=True
    )
    await hass.async_block_till_done()
    assert mock_config_entry.runtime_data is coordinator


async def test_reset_learning_forgets_the_Journeys(
    hass: HomeAssistant,
    mock_world: SimpleNamespace,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The button empties the record, and it stays empty after a reload."""
    await setup_integration(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    coordinator.journeys.load(
        {
            **coordinator.journeys.dump(),
            "records": [
                {
                    "who": "x",
                    "mode": "Driving",
                    "out": "dropped",
                    "err": None,
                    "under": None,
                    "cs": [],
                }
            ],
        }
    )
    await coordinator.async_refresh()
    assert hass.states.get("sensor.house_journeys_recorded").state == "1"

    await hass.services.async_call(
        "button", "press", {"entity_id": "button.house_reset_learning"}, blocking=True
    )
    assert hass.states.get("sensor.house_journeys_recorded").state == "0"
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.house_journeys_recorded").state == "0"
