"""Diagnostics hold what helps debugging, and nothing that identifies the home or its people."""

import json
from types import SimpleNamespace

from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.presence_arrival.diagnostics import (
    TO_REDACT,
    async_get_config_entry_diagnostics,
)

from . import ALEX_HOSTNAME, ALEX_MAC, HOME_LAT, HOME_LON, HOST, setup_integration
from .conftest import on_the_network

REDACTED = "**REDACTED**"


async def test_diagnostics_hold_none_of_the_redacted_fields(
    hass: HomeAssistant,
    mock_world: SimpleNamespace,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Keys, addresses, IDs, MACs, hostnames, coordinates and names are nowhere in the dump."""
    mock_world.omada.async_get_clients.return_value = on_the_network(ALEX_MAC)
    hass.states.async_set(
        "device_tracker.alex_phone", "not_home", {"latitude": 51.4321, "longitude": 0.1234}
    )
    await setup_integration(hass, mock_config_entry)
    diagnostics = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    text = json.dumps(diagnostics)

    for secret in (
        HOST,
        "controller-0001",
        "Home site",
        "omada-secret-key",
        "google-secret-key",
        "cd" * 32,  # the saved certificate's fingerprint
        ALEX_MAC,
        ALEX_HOSTNAME,
        str(HOME_LAT),
        str(HOME_LON),
        "51.4321",
        "0.1234",
        "Alex",
        "Sam",
        "person.alex",
        "device_tracker.alex_phone",
        "person.sam",
        "device_tracker.sam_phone",
    ):
        assert secret not in text, secret

    assert diagnostics["entry_data"]["omada"]["host"] == REDACTED
    assert diagnostics["entry_data"]["home"]["latitude"] == REDACTED
    assert [r["name"] for r in diagnostics["residents"]] == ["Resident 1", "Resident 2"]
    assert [r["name"] for r in diagnostics["state"]["residents"]] == ["Resident 1", "Resident 2"]
    assert diagnostics["state"]["house"] == "home"
    assert diagnostics["state"]["dry_run"] is True
    assert diagnostics["state"]["residents"][0]["on_network"] is True
    assert {"host", "latitude", "longitude", "phone_mac", "phone_hostname"} <= TO_REDACT
