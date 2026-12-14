"""Fixtures: the device client mocked where the integration imports it, and a config entry.

The tests mock the client, never the coordinator or `hass`, and reach no
network (pytest-socket blocks it). The `hass` fixture of pytest-homeassistant
loads custom_components/ by default.
"""

from collections.abc import Generator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.const import CONF_HOST
from pytest_homeassistant.common import MockConfigEntry

from custom_components.presence_arrival.const import DOMAIN

from . import DEVICE_ID, HOST, STATUS


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Keep a config flow test from setting up the entry it creates."""
    with patch("custom_components.presence_arrival.async_setup_entry", return_value=None) as mock:
        yield mock


@pytest.fixture
def mock_client() -> Generator[MagicMock]:
    """The device client, patched in __init__.py and config_flow.py, answering STATUS."""
    with (
        patch(
            "custom_components.presence_arrival.PresenceArrivalClient", autospec=True
        ) as client_class,
        patch(
            "custom_components.presence_arrival.config_flow.PresenceArrivalClient", new=client_class
        ),
    ):
        client = client_class.return_value
        client.async_get_status.return_value = STATUS
        yield client


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """A config entry for the device at HOST, as the config flow creates it."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=STATUS.name,
        unique_id=DEVICE_ID,
        data={CONF_HOST: HOST},
    )
