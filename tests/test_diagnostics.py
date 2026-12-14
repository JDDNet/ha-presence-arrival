"""Diagnostics hold what helps debugging, and nothing that identifies the home."""

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.presence_arrival.diagnostics import TO_REDACT

from . import DEVICE_ID, HOST, setup_integration

REDACTED = "**REDACTED**"


@pytest.mark.usefixtures("mock_client")
async def test_diagnostics_are_redacted(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Every TO_REDACT key is redacted, and the value is kept."""
    await setup_integration(hass, mock_config_entry)
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, mock_config_entry)

    assert diagnostics["entry_data"] == {"host": REDACTED}
    assert diagnostics["status"] == {"device_id": REDACTED, "name": "Demo", "value": 21.5}
    assert HOST not in str(diagnostics)
    assert DEVICE_ID not in str(diagnostics)
    assert {"host", "device_id"} <= TO_REDACT
