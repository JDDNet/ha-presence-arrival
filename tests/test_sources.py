"""The sources and travel-time services as the engine wires them: repairs, certificates, fallbacks."""

from types import SimpleNamespace

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant.common import MockConfigEntry

from custom_components.presence_arrival.const import DOMAIN
from custom_components.presence_arrival.transport import PresenceArrivalAuthError
from custom_components.presence_arrival.travel_time import TravelTimeAuthError

from . import setup_integration
from .test_journeys import heading_home


async def test_a_changed_certificate_is_a_repair_and_polling_goes_on(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    mock_world: SimpleNamespace,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The handshake check notices it, the source stays connected, and the issue holds no secret."""
    mock_world.transport.fingerprint_changed = True
    mock_world.transport.fingerprint = "ef" * 32
    await setup_integration(hass, mock_config_entry)

    issue = issue_registry.async_get_issue(DOMAIN, "certificate_changed_omada")
    assert issue is not None
    assert "omada-secret-key" not in str(issue.translation_placeholders)
    mock_world.transport.async_check_certificate.assert_awaited()
    assert hass.states.get("binary_sensor.house_omada_connected").state == "on"


async def test_a_rejected_omada_credential_is_a_repair(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    mock_world: SimpleNamespace,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Omada refusing the key reports a repair and shows the source as not connected."""
    mock_world.omada.async_get_clients.side_effect = PresenceArrivalAuthError
    await setup_integration(hass, mock_config_entry)

    assert issue_registry.async_get_issue(DOMAIN, "credential_rejected_omada") is not None
    assert hass.states.get("binary_sensor.house_omada_connected").state == "off"


async def test_a_rejected_google_key_falls_through_to_waze_and_is_a_repair(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    issue_registry: ir.IssueRegistry,
    mock_world: SimpleNamespace,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Google refusing its key never stops the Journey: Waze answers, and Google is reported."""
    mock_world.google.async_get_travel_time.side_effect = TravelTimeAuthError
    await heading_home(hass, freezer, mock_config_entry, mock_world)

    assert issue_registry.async_get_issue(DOMAIN, "credential_rejected_google") is not None
    mock_world.waze.async_get_travel_time.assert_awaited()
    assert hass.states.get("sensor.alex_estimated_arrival").state not in ("unknown", "unavailable")
    assert hass.states.get("sensor.house_waze_requests_today").state != "0"
