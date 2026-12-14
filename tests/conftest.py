"""Fixtures: the sources and travel-time clients mocked where the integration imports them, and a config entry.

The tests mock the clients, never the coordinator or `hass`, and reach no
network (pytest-socket blocks it). The `hass` fixture of pytest-homeassistant
loads custom_components/ by default.
"""

from collections.abc import Generator
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.const import (
    CONF_HOST,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_VERIFY_SSL,
)
from pytest_homeassistant.common import MockConfigEntry

from custom_components.presence_arrival.const import (
    CONF_API_KEY,
    CONF_CONTROLLER_ID,
    CONF_FINGERPRINT,
    CONF_GOOGLE_API_KEY,
    CONF_HOME,
    CONF_OMADA,
    CONF_PERSON,
    CONF_PHONE_HOSTNAME,
    CONF_PHONE_MAC,
    CONF_SITE,
    CONF_TRACKER,
    CONF_TRAVEL_TIME,
    DEFAULT_OPTIONS,
    DOMAIN,
    SUBENTRY_RESIDENT,
)
from custom_components.presence_arrival.omada import OmadaClientEntry

from . import ALEX_HOSTNAME, ALEX_MAC, HOME_LAT, HOME_LON, HOST

COORDINATOR = "custom_components.presence_arrival.coordinator"


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Keep a config flow test from setting up the entry it creates."""
    with patch("custom_components.presence_arrival.async_setup_entry", return_value=None) as mock:
        yield mock


@pytest.fixture
def mock_world(hass_storage: dict) -> Generator[SimpleNamespace]:
    """The network and travel-time services, answering from what the test sets on it.

    `omada.clients` is who Omada lists; `transport` stands in for every source's HTTPS
    transport; `google` answers every travel time.
    """
    world = SimpleNamespace(
        omada=MagicMock(),
        transport=MagicMock(),
        google=MagicMock(),
        waze=MagicMock(),
        storage=hass_storage,
    )
    world.omada.async_get_clients = AsyncMock(return_value=[])
    world.transport.async_check_certificate = AsyncMock()
    world.transport.fingerprint_changed = False
    world.transport.fingerprint = "ab" * 32
    world.google.async_get_travel_time = AsyncMock(return_value=1800)
    world.waze.async_get_travel_time = AsyncMock(return_value=1800)
    with (
        patch(f"{COORDINATOR}.make_transport", return_value=world.transport),
        patch(f"{COORDINATOR}.OmadaClient", return_value=world.omada),
        patch(f"{COORDINATOR}.GoogleTravelTimeClient", return_value=world.google),
        patch(f"{COORDINATOR}.WazeTravelTimeClient", return_value=world.waze),
        patch(f"{COORDINATOR}.get_async_client"),
    ):
        yield world


def on_the_network(*macs: str) -> list[OmadaClientEntry]:
    """What Omada lists when these phones are on the Wi-Fi."""
    return [OmadaClientEntry(mac=mac, active=True, hostname=None) for mac in macs]


def resident(person: str, name: str, mac: str = "", hostname: str = "") -> ConfigSubentryData:
    """A Resident's subentry, as the config flow saves it."""
    data = {CONF_PERSON: f"person.{person}", CONF_TRACKER: f"device_tracker.{person}_phone"}
    if mac:
        data[CONF_PHONE_MAC] = mac
    if hostname:
        data[CONF_PHONE_HOSTNAME] = hostname
    return ConfigSubentryData(
        data=data, subentry_type=SUBENTRY_RESIDENT, title=name, unique_id=f"person.{person}"
    )


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """An entry as the wizard saves it: Omada, a Google key, and Alex and Sam as Residents."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Presence & Arrival",
        data={
            CONF_HOME: {CONF_LATITUDE: HOME_LAT, CONF_LONGITUDE: HOME_LON},
            CONF_OMADA: {
                CONF_HOST: HOST,
                CONF_VERIFY_SSL: True,
                CONF_CONTROLLER_ID: "controller-0001",
                CONF_SITE: "Home site",
                CONF_API_KEY: "omada-secret-key",
                CONF_FINGERPRINT: "cd" * 32,
            },
            CONF_TRAVEL_TIME: {CONF_GOOGLE_API_KEY: "google-secret-key"},
        },
        options=dict(DEFAULT_OPTIONS),
        subentries_data=[
            resident("alex", "Alex", ALEX_MAC, ALEX_HOSTNAME),
            resident("sam", "Sam"),
        ],
    )
