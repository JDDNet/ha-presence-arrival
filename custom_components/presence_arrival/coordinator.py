"""The coordinators of the Presence & Arrival integration.

One per source (Omada, OPNsense) reads who is on the network; the engine
coordinator runs once a minute: it refreshes the sources, reads each Resident's
Companion GPS tracker (never the `person`), works out who is in, the house's Home
or Away and the Journeys, asks the travel-time services, fires the events and keeps
everything the logic remembers in storage.
"""

import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, override

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_LATITUDE, CONF_LONGITUDE, CONF_PORT, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.httpx_client import get_async_client
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util import ssl as ha_ssl

from . import repairs
from .api import PresenceArrivalError
from .const import (
    CONF_API_KEY,
    CONF_API_SECRET,
    CONF_AWAY_AFTER_MINUTES,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_CONTROLLER_ID,
    CONF_DRY_RUN,
    CONF_FINGERPRINT,
    CONF_GOOGLE_API_KEY,
    CONF_HERE_API_KEY,
    CONF_HOME,
    CONF_OMADA,
    CONF_OPNSENSE,
    CONF_PHONE_HOSTNAME,
    CONF_PHONE_MAC,
    CONF_PRESENCE_OVERRIDE,
    CONF_SITE,
    CONF_TRACKER,
    CONF_TRAVEL_TIME,
    DEFAULT_OPTIONS,
    DOMAIN,
    EVENT_ARRIVAL,
    EVENT_JOURNEY_ENDED,
    LOGGER,
    SCAN_INTERVAL,
    STORAGE_VERSION,
    SUBENTRY_RESIDENT,
)
from .logic.journeys import Ask, Journeys, JourneySettings, JourneyView, Reading, distance_km
from .logic.presence import (
    LOCATION_MAX_AGE,
    Client,
    HouseTracker,
    Location,
    Resident,
    on_network,
    resident_is_in,
)
from .logic.travel import MAX_SECONDS, SERVICES
from .omada import OmadaClient
from .opnsense import OpnsenseClient
from .transport import PresenceArrivalAuthError, SecureTransport
from .travel_time import (
    GoogleTravelTimeClient,
    HereTravelTimeClient,
    TravelMode,
    TravelTimeAuthError,
    WazeTravelTimeClient,
)

# A config entry whose runtime_data is the engine coordinator. It lives here, not in
# __init__.py, so the platforms can import it without a circular import.
type PresenceArrivalConfigEntry = ConfigEntry[PresenceArrivalCoordinator]

WHEREABOUTS = (
    "home",
    "on_the_network",
    "out",
    "heading_home",
    "location_unknown",
    "location_out_of_date",
)


def make_transport(hass: HomeAssistant, cfg: dict[str, Any]) -> SecureTransport:
    """An unpinned transport for polling, with Home Assistant's own TLS context."""
    verify = cfg.get(CONF_VERIFY_SSL, True)
    return SecureTransport(
        cfg[CONF_HOST],
        async_get_clientsession(hass, verify_ssl=verify),
        port=cfg.get(CONF_PORT),
        verify_ssl=verify,
        known_fingerprint=cfg.get(CONF_FINGERPRINT),
        ssl_context=ha_ssl.get_default_context()
        if verify
        else ha_ssl.get_default_no_verify_context(),
    )


class SourceCoordinator(DataUpdateCoordinator[list[Client]]):
    """One source of who is on the network. The engine refreshes it; it never polls alone."""

    config_entry: PresenceArrivalConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: PresenceArrivalConfigEntry, service: str
    ) -> None:
        """Read `service` ("omada" or "opnsense") with the credential saved in `entry`."""
        super().__init__(hass, LOGGER, config_entry=entry, name=f"{DOMAIN} {service}")
        self.service = service
        cfg = entry.data[service]
        self._transport = make_transport(hass, cfg)
        self._fetch: Callable[[], Awaitable[list[Client]]]
        if service == CONF_OMADA:
            omada = OmadaClient(
                self._transport,
                cfg[CONF_CONTROLLER_ID],
                cfg[CONF_SITE],
                client_id=cfg.get(CONF_CLIENT_ID),
                client_secret=cfg.get(CONF_CLIENT_SECRET),
                api_key=cfg.get(CONF_API_KEY),
            )

            async def fetch_omada() -> list[Client]:
                return [
                    Client(c.mac, c.hostname) for c in await omada.async_get_clients() if c.active
                ]

            self._fetch = fetch_omada
        else:
            opnsense = OpnsenseClient(self._transport, cfg[CONF_API_KEY], cfg[CONF_API_SECRET])

            async def fetch_opnsense() -> list[Client]:
                return [Client(e.mac) for e in await opnsense.async_get_arp() if not e.expired]

            self._fetch = fetch_opnsense

    @override
    async def _async_update_data(self) -> list[Client]:
        """Read the clients; a failure leaves the source unconnected, never the engine."""
        with contextlib.suppress(PresenceArrivalError):  # the read below reports it
            await self._transport.async_check_certificate()
        if self._transport.fingerprint_changed:
            repairs.async_report_certificate_changed(
                self.hass, self.config_entry, self.service, self._transport.fingerprint or ""
            )
        else:
            repairs.async_clear(self.hass, repairs.CERTIFICATE_CHANGED, self.service)
        try:
            clients = await self._fetch()
        except PresenceArrivalAuthError as err:
            repairs.async_report_rejected_credential(self.hass, self.config_entry, self.service)
            raise self._failed() from err
        except PresenceArrivalError as err:
            raise self._failed() from err
        repairs.async_clear(self.hass, repairs.CREDENTIAL_REJECTED, self.service)
        return clients

    def _failed(self) -> UpdateFailed:
        # Never the error's text: only which source failed.
        return UpdateFailed(
            translation_domain=DOMAIN,
            translation_key="source_failed",
            translation_placeholders={"service": repairs.SERVICE_NAMES[self.service]},
        )


@dataclass(frozen=True)
class ResidentData:
    """What the entities show of one Resident."""

    name: str
    is_in: bool
    on_network: bool | None
    whereabouts: str
    distance_km: float | None
    journey: JourneyView | None


@dataclass(frozen=True)
class PresenceData:
    """What the entities show: every Resident and the house."""

    residents: dict[str, ResidentData] = field(default_factory=dict)
    house: str = "home"  # "home" or "away", after the minutes and the Presence override
    reason: str = "phones"  # "phones" or "presence_override"
    override: str = "auto"
    dry_run: bool = True
    journeys_recorded: int = 0
    learning_in_use: bool = False
    requests_today: dict[str, int] = field(default_factory=dict)
    connected: dict[str, bool | None] = field(default_factory=dict)  # None: not set up


class PresenceArrivalCoordinator(DataUpdateCoordinator[PresenceData]):
    """The engine: runs every SCAN_INTERVAL; its entities read `data`."""

    config_entry: PresenceArrivalConfigEntry

    def __init__(self, hass: HomeAssistant, entry: PresenceArrivalConfigEntry) -> None:
        """Read the sources saved in `entry`, with the Journeys kept in storage."""
        super().__init__(
            hass, LOGGER, config_entry=entry, name=DOMAIN, update_interval=SCAN_INTERVAL
        )
        self.sources = {
            service: SourceCoordinator(hass, entry, service)
            for service in (CONF_OMADA, CONF_OPNSENSE)
            if service in entry.data
        }
        home = entry.data[CONF_HOME]
        self.home = (home[CONF_LATITUDE], home[CONF_LONGITUDE])
        keys = entry.data.get(CONF_TRAVEL_TIME, {})
        session = async_get_clientsession(hass)
        self._travel: dict[str, Any] = {"waze": WazeTravelTimeClient(client=get_async_client(hass))}
        if keys.get(CONF_GOOGLE_API_KEY):
            self._travel["google"] = GoogleTravelTimeClient(session, keys[CONF_GOOGLE_API_KEY])
        if keys.get(CONF_HERE_API_KEY):
            self._travel["here"] = HereTravelTimeClient(session, keys[CONF_HERE_API_KEY])
        self._settings = JourneySettings(services=tuple(s for s in SERVICES if s in self._travel))
        self.journeys = Journeys(self.home, self._settings)
        minutes = self.options[CONF_AWAY_AFTER_MINUTES]
        self.house_tracker = HouseTracker(int(minutes))
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._previous_in: dict[str, bool] = {}
        self._previous_house = "home"
        self.residents_loaded = self.residents_signature()

    @property
    def options(self) -> dict[str, Any]:
        """The entry's options, with their defaults."""
        return DEFAULT_OPTIONS | dict(self.config_entry.options)

    def residents_signature(self) -> dict[str, tuple[str, dict[str, Any]]]:
        """The Residents now: what a change of them must reload for."""
        return {
            sid: (s.title, dict(s.data))
            for sid, s in self.config_entry.subentries.items()
            if s.subentry_type == SUBENTRY_RESIDENT
        }

    async def async_load(self) -> None:
        """Take back the Journeys, timers and learning kept before the restart or reload."""
        saved = await self._store.async_load()
        if not saved:
            return
        try:
            self.journeys.load(saved["journeys"])
            self.house_tracker.load(saved["house"])
            self._previous_in = dict(saved["previous_in"])
            self._previous_house = saved["previous_house"]
        except KeyError, TypeError, ValueError:
            LOGGER.warning("The saved Journeys could not be read: starting afresh")
            self.journeys = Journeys(self.home, self._settings)

    async def async_save(self) -> None:
        """Keep everything the logic remembers."""
        await self._store.async_save(
            {
                "journeys": self.journeys.dump(),
                "house": self.house_tracker.dump(),
                "previous_in": self._previous_in,
                "previous_house": self._previous_house,
            }
        )

    async def async_set_option(self, key: str, value: Any) -> None:
        """Change one option (the dry run, the Presence override) and show it at once."""
        self.hass.config_entries.async_update_entry(
            self.config_entry, options={**self.config_entry.options, key: value}
        )
        await self.async_refresh()

    async def async_reset_learning(self) -> None:
        """Forget the Journeys recorded and what they taught."""
        self.journeys.reset()
        await self.async_save()
        await self.async_refresh()

    @override
    async def _async_update_data(self) -> PresenceData:
        """Run the engine for this minute."""
        now = dt_util.utcnow()
        for source in self.sources.values():
            await source.async_refresh()
        omada = self._clients(CONF_OMADA)
        arp = self._clients(CONF_OPNSENSE)
        options = self.options

        states: dict[str, tuple[str, bool | None, bool, Reading, str]] = {}
        readings: dict[str, Reading] = {}
        for sid, (title, data) in self.residents_signature().items():
            resident = Resident(title, data.get(CONF_PHONE_MAC, ""), data.get(CONF_PHONE_HOSTNAME))
            on_net = on_network(resident, omada, arp)
            state = self.hass.states.get(data[CONF_TRACKER])
            location = None if state is None else Location(state.state, state.last_updated)
            is_in = resident_is_in(on_net, location, now)
            readings[sid] = Reading(
                is_in=is_in,
                at_home=on_net is True or (location is not None and location.state == "home"),
                lat=_number(state, "latitude"),
                lon=_number(state, "longitude"),
                speed=_number(state, "speed"),
            )
            states[sid] = (title, on_net, is_in, readings[sid], _location_kind(location, now))

        decision = self.house_tracker.update(
            now,
            [r.is_in for r in readings.values()],
            options[CONF_PRESENCE_OVERRIDE],
            options[CONF_DRY_RUN],
        )
        for ask in self.journeys.update(now, decision.house, readings):
            await self._answer(ask, now)

        self._fire_events(now, decision.house, states)
        self._previous_in = {sid: s[2] for sid, s in states.items()}
        self._previous_house = decision.house
        await self.async_save()

        residents = {}
        for sid, (title, on_net, is_in, reading, kind) in states.items():
            view = self.journeys.journey(sid)
            residents[sid] = ResidentData(
                name=title,
                is_in=is_in,
                on_network=on_net,
                whereabouts=_whereabouts(view, kind, on_net),
                distance_km=None
                if reading.lat is None or reading.lon is None
                else round(distance_km(self.home, (reading.lat, reading.lon)), 2),
                journey=view,
            )
        learned = self.journeys.learned
        return PresenceData(
            residents=residents,
            house=decision.house,
            reason="phones" if options[CONF_PRESENCE_OVERRIDE] == "auto" else "presence_override",
            override=options[CONF_PRESENCE_OVERRIDE],
            dry_run=options[CONF_DRY_RUN],
            journeys_recorded=learned.n,
            learning_in_use=learned.ready,
            requests_today={s: self.journeys.budget.asked_today(s, now) for s in SERVICES},
            connected={
                s: (self.sources[s].last_update_success if s in self.sources else None)
                for s in (CONF_OMADA, CONF_OPNSENSE)
            },
        )

    def _clients(self, service: str) -> list[Client] | None:
        source = self.sources.get(service)
        return source.data if source and source.last_update_success else None

    async def _answer(self, ask: Ask, now: datetime) -> None:
        """Try the services in order until one gives a travel time."""
        mode = TravelMode(ask.mode.lower())
        for service in ask.services:
            seconds: int | None = None
            try:
                seconds = await self._travel[service].async_get_travel_time(
                    (ask.lat, ask.lon), self.home, mode
                )
            except TravelTimeAuthError:
                repairs.async_report_rejected_credential(self.hass, self.config_entry, service)
            except PresenceArrivalError, aiohttp.ClientError:
                LOGGER.debug("The %s travel time failed", service)
            else:
                repairs.async_clear(self.hass, repairs.CREDENTIAL_REJECTED, service)
                if not 0 <= seconds < MAX_SECONDS:
                    seconds = None
            self.journeys.answer(ask.name, service, seconds, now)
            if seconds is not None:
                return

    def _fire_events(
        self,
        now: datetime,
        house: str,
        states: dict[str, tuple[str, bool | None, bool, Reading, str]],
    ) -> None:
        """An Arrival, and each Journey that ended. Never a coordinate, MAC or hostname."""
        for sid, (title, _, is_in, _, _) in states.items():
            if is_in and self._previous_in.get(sid) is False and self._previous_house == "away":
                self.hass.bus.async_fire(EVENT_ARRIVAL, {"resident": title, "at": now.isoformat()})
        for ended in self.journeys.ended:
            if ended.name not in states:
                continue
            self.hass.bus.async_fire(
                EVENT_JOURNEY_ENDED,
                {
                    "resident": states[ended.name][0],
                    "outcome": ended.outcome,
                    "started": ended.started.isoformat(),
                    "ended": ended.ended.isoformat(),
                    "travel_mode": ended.mode,
                    "error_minutes": ended.error_minutes,
                },
            )


def _number(state: Any, attribute: str) -> float | None:
    value = None if state is None else state.attributes.get(attribute)
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def _location_kind(location: Location | None, now: datetime) -> str:
    """What the phone's location says: "home", "unknown", "stale" or "out"."""
    if location is None or location.state in ("unknown", "unavailable") or location.updated is None:
        return "unknown"
    if location.state == "home":
        return "home"
    return "stale" if now - location.updated > LOCATION_MAX_AGE else "out"


def _whereabouts(view: JourneyView | None, kind: str, on_net: bool | None) -> str:
    if view is not None:
        return "heading_home"
    if kind == "home":
        return "home"
    if on_net:
        return "on_the_network"
    return {
        "unknown": "location_unknown",
        "stale": "location_out_of_date",
        "out": "out",
    }[kind]
