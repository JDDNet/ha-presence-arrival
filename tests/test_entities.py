"""The entities, and the devices they belong to, exactly as the agreed list names them."""

from types import SimpleNamespace

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, mock_restore_cache_with_extra_data

from custom_components.presence_arrival.const import DOMAIN

from . import ALEX_MAC, setup_integration
from .conftest import on_the_network

RESIDENT_ENTITIES = {
    "binary_sensor.{}_in",
    "binary_sensor.{}_on_network",
    "sensor.{}_whereabouts",
    "sensor.{}_estimated_arrival",
    "sensor.{}_certainty",
    "sensor.{}_travel_mode",
    "sensor.{}_distance",
}
HOUSE_ENTITIES = {
    "binary_sensor.house_occupied",
    "sensor.house_presence_reason",
    "select.house_presence_override",
    "button.house_reset_learning",
    "sensor.house_journeys_recorded",
    "binary_sensor.house_omada_connected",
    "binary_sensor.house_opnsense_connected",
    "sensor.house_google_requests_today",
    "sensor.house_here_requests_today",
    "sensor.house_waze_requests_today",
    "switch.house_dry_run",
}


async def test_every_entity_id_and_device_is_the_agreed_one(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
    mock_world: SimpleNamespace,
    mock_config_entry: MockConfigEntry,
) -> None:
    """One device per Resident, named after them, and the House's; ids come from the device name."""
    await setup_integration(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED

    entries = er.async_entries_for_config_entry(entity_registry, mock_config_entry.entry_id)
    expected = HOUSE_ENTITIES | {e.format(n) for e in RESIDENT_ENTITIES for n in ("alex", "sam")}
    assert {e.entity_id for e in entries} == expected

    devices = dr.async_entries_for_config_entry(device_registry, mock_config_entry.entry_id)
    assert sorted(d.name for d in devices) == ["Alex", "House", "Sam"]
    for entry in entries:
        device = device_registry.async_get(entry.device_id)
        owner = "House" if entry.entity_id.split(".")[1].startswith("house_") else None
        assert device.name == (owner or entry.entity_id.split(".")[1].split("_")[0].title())
    assert all(d.identifiers and next(iter(d.identifiers))[0] == DOMAIN for d in devices)


async def test_the_dry_run_is_on_at_first_setup(
    hass: HomeAssistant, mock_world: SimpleNamespace, mock_config_entry: MockConfigEntry
) -> None:
    """Dry run starts on; turning it off is kept in the entry's options."""
    await setup_integration(hass, mock_config_entry)
    assert hass.states.get("switch.house_dry_run").state == STATE_ON

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.house_dry_run"}, blocking=True
    )
    assert hass.states.get("switch.house_dry_run").state == STATE_OFF
    assert mock_config_entry.options["dry_run"] is False


async def test_the_resident_who_is_on_the_network_is_in(
    hass: HomeAssistant, mock_world: SimpleNamespace, mock_config_entry: MockConfigEntry
) -> None:
    """On the network and location combined (ADR 0016), read from the Resident's tracker."""
    mock_world.omada.async_get_clients.return_value = on_the_network(ALEX_MAC)
    hass.states.async_set(
        "device_tracker.alex_phone", "not_home", {"latitude": 51.5, "longitude": 0.2}
    )
    hass.states.async_set("person.alex", "home")  # the person is never what is followed
    await setup_integration(hass, mock_config_entry)

    assert hass.states.get("binary_sensor.alex_on_network").state == STATE_ON
    assert hass.states.get("binary_sensor.alex_in").state == STATE_ON
    assert hass.states.get("sensor.alex_whereabouts").state == "on_the_network"
    assert float(hass.states.get("sensor.alex_distance").state) == 55.6  # km, from zone.home
    assert hass.states.get("sensor.alex_estimated_arrival").state == STATE_UNKNOWN
    assert hass.states.get("sensor.alex_certainty").state == STATE_UNKNOWN
    assert hass.states.get("binary_sensor.house_occupied").state == STATE_ON
    assert hass.states.get("sensor.house_presence_reason").state == "phones"


async def test_on_the_network_is_unavailable_when_no_source_answers(
    hass: HomeAssistant, mock_world: SimpleNamespace, mock_config_entry: MockConfigEntry
) -> None:
    """Both sources failing leaves location alone to decide, and shows the source as not connected."""
    from custom_components.presence_arrival.api import PresenceArrivalConnectionError

    mock_world.omada.async_get_clients.side_effect = PresenceArrivalConnectionError
    hass.states.async_set("device_tracker.alex_phone", "not_home")
    await setup_integration(hass, mock_config_entry)

    assert hass.states.get("binary_sensor.alex_on_network").state == STATE_UNAVAILABLE
    assert hass.states.get("binary_sensor.alex_in").state == STATE_OFF
    assert hass.states.get("binary_sensor.house_omada_connected").state == STATE_OFF
    assert hass.states.get("binary_sensor.house_opnsense_connected").state == STATE_UNKNOWN


async def test_the_presence_override_decides_the_house(
    hass: HomeAssistant, mock_world: SimpleNamespace, mock_config_entry: MockConfigEntry
) -> None:
    """Away from the select wins at once, and the House says why."""
    await setup_integration(hass, mock_config_entry)
    assert hass.states.get("select.house_presence_override").state == "auto"

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.house_presence_override", "option": "away"},
        blocking=True,
    )
    assert hass.states.get("binary_sensor.house_occupied").state == STATE_OFF
    assert hass.states.get("sensor.house_presence_reason").state == "presence_override"


async def test_a_sensor_restores_its_last_value_while_its_source_cannot_be_read(
    hass: HomeAssistant, mock_world: SimpleNamespace, mock_config_entry: MockConfigEntry
) -> None:
    """With Omada failing and no location from the phone, Alex's distance is what it last was."""
    from custom_components.presence_arrival.api import PresenceArrivalConnectionError

    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State("sensor.alex_distance", "12.3"),
                {"native_value": 12.3, "native_unit_of_measurement": "km"},
            )
        ],
    )
    mock_world.omada.async_get_clients.side_effect = PresenceArrivalConnectionError
    hass.states.async_set("device_tracker.alex_phone", "not_home")
    await setup_integration(hass, mock_config_entry)

    assert hass.states.get("binary_sensor.alex_on_network").state == STATE_UNAVAILABLE
    assert float(hass.states.get("sensor.alex_distance").state) == 12.3
    assert hass.states.get("sensor.sam_distance").state == STATE_UNKNOWN
