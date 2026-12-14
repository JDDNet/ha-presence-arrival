"""The sensor platform: its entities, and what happens when the device stops answering."""

from collections.abc import Generator
from unittest.mock import MagicMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_UNAVAILABLE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from custom_components.presence_arrival.api import PresenceArrivalConnectionError
from custom_components.presence_arrival.const import SCAN_INTERVAL

from . import setup_integration


@pytest.fixture(autouse=True)
def only_sensor() -> Generator[None]:
    """Set up only this platform, so the snapshot holds only its entities."""
    with patch("custom_components.presence_arrival.PLATFORMS", [Platform.SENSOR]):
        yield


@pytest.mark.usefixtures("mock_client")
async def test_entities(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Every sensor's registry entry and state; `pytest --snapshot-update` rewrites them."""
    await setup_integration(hass, mock_config_entry)
    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


async def test_unavailable_and_back(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """A failed poll makes the sensor unavailable; the next good one restores it."""
    await setup_integration(hass, mock_config_entry)
    entity_id = "sensor.demo_value"
    assert hass.states.get(entity_id).state == "21.5"

    mock_client.async_get_status.side_effect = PresenceArrivalConnectionError
    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE

    mock_client.async_get_status.side_effect = None
    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "21.5"
