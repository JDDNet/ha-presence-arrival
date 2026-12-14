"""The setup wizard, Add Resident, Configure, Reconfigure, Reauth and the repairs.

The services' clients are mocked where config_flow.py imports them; the flows
run through Home Assistant's own flow managers, never by calling a step.
"""

import json
from collections.abc import Generator
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.components.repairs import repairs_flow_manager
from homeassistant.config_entries import SOURCE_USER, ConfigSubentryData
from homeassistant.const import (
    CONF_HOST,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_PORT,
    CONF_VERIFY_SSL,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry

from custom_components.presence_arrival import repairs
from custom_components.presence_arrival.api import (
    PresenceArrivalConnectionError,
    PresenceArrivalDataError,
)
from custom_components.presence_arrival.config_flow import (
    OMADA_SCHEMA,
    OPNSENSE_SCHEMA,
    SECRET_KEYS,
    TRAVEL_TIME_SCHEMA,
    host_error,
)
from custom_components.presence_arrival.const import DOMAIN
from custom_components.presence_arrival.omada import OmadaClientEntry
from custom_components.presence_arrival.transport import (
    PresenceArrivalAuthError,
    PresenceArrivalCertificateError,
)
from custom_components.presence_arrival.travel_time import (
    TravelTimeApiNotEnabledError,
    TravelTimeAuthError,
    TravelTimeRateLimitedError,
)

CF = "custom_components.presence_arrival.config_flow"
FINGERPRINT = "ab" * 32
NEW_FINGERPRINT = "cd" * 32
HOME = {CONF_LATITUDE: 51.5, CONF_LONGITUDE: -0.12}
OMADA = {
    CONF_HOST: "omada.example.test",
    CONF_VERIFY_SSL: True,
    "controller_id": "ctrl-1",
    "site": "Home",
    "api_key": "omada-key-secret",
}
OPNSENSE = {
    CONF_HOST: "opnsense.example.test",
    CONF_VERIFY_SSL: False,
    "api_key": "opn-key-secret",
    "api_secret": "opn-secret-secret",
}
KEYS = {"google_api_key": "google-secret", "here_api_key": "here-secret"}
PHONE = "aa:bb:cc:dd:ee:ff"
PERSON = "person.alex"
TRACKER = "device_tracker.alex_phone"


@pytest.fixture
def services() -> Generator[SimpleNamespace]:
    """Omada, OPNsense, Google and HERE, each answering well; the transport records FINGERPRINT."""
    with (
        patch(f"{CF}.OmadaClient", autospec=True) as omada,
        patch(f"{CF}.OpnsenseClient", autospec=True) as opnsense,
        patch(f"{CF}.GoogleTravelTimeClient", autospec=True) as google,
        patch(f"{CF}.HereTravelTimeClient", autospec=True) as here,
        patch(f"{CF}.SecureTransport", autospec=True) as transport,
    ):
        omada.return_value.async_get_clients.return_value = [
            OmadaClientEntry(mac=PHONE, active=True, hostname="alex-phone"),
            OmadaClientEntry(mac="11:22:33:44:55:66", active=False),
        ]
        opnsense.return_value.async_get_arp.return_value = []
        _certificate_is(transport, FINGERPRINT)
        yield SimpleNamespace(
            omada=omada, opnsense=opnsense, google=google, here=here, transport=transport
        )


def _certificate_is(transport: object, fingerprint: str) -> None:
    """Every connection the transport makes, the pre-flight included, meets `fingerprint`."""
    transport.return_value.fingerprint = fingerprint
    transport.return_value.async_read_fingerprint.return_value = fingerprint


def _credentialed(transport: object) -> list[dict]:
    """The keyword arguments of each transport built to carry a credential (pinned)."""
    return [c.kwargs for c in transport.call_args_list if c.kwargs.get("pin_fingerprint")]


def _entry(**overrides: object) -> MockConfigEntry:
    """A set-up entry with every service configured."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Presence & Arrival",
        unique_id=None,
        data={
            "home": HOME,
            "omada": OMADA | {"fingerprint": FINGERPRINT},
            "opnsense": OPNSENSE | {"fingerprint": FINGERPRINT},
            "travel_time": KEYS,
        },
        options={"dry_run": True, "presence_override": "auto", "away_after_minutes": 10},
        **overrides,
    )


async def _submit(hass: HomeAssistant, result: dict, user_input: dict) -> dict:
    return await hass.config_entries.flow.async_configure(result["flow_id"], user_input)


# --- The wizard --------------------------------------------------------------


@pytest.mark.usefixtures("mock_setup_entry")
async def test_wizard_with_every_service(hass: HomeAssistant, services: SimpleNamespace) -> None:
    """Home, Network, Omada, OPNsense and Travel time, each tested, make one entry."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "user")
    result = await _submit(hass, result, HOME)
    assert result["step_id"] == "network"
    result = await _submit(hass, result, {"use_omada": True, "use_opnsense": True})
    assert result["step_id"] == "omada"
    result = await _submit(hass, result, OMADA)
    assert result["step_id"] == "opnsense"
    services.omada.return_value.async_get_clients.assert_awaited_once()
    result = await _submit(hass, result, OPNSENSE)
    assert result["step_id"] == "travel_time"
    services.opnsense.return_value.async_get_arp.assert_awaited_once()
    result = await _submit(hass, result, KEYS)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        "home": HOME,
        "omada": OMADA | {"fingerprint": FINGERPRINT},
        "opnsense": OPNSENSE | {"fingerprint": FINGERPRINT},
        "travel_time": KEYS,
    }
    # Each credential went only over the certificate that was read and saved.
    assert [k["known_fingerprint"] for k in _credentialed(services.transport)] == [
        FINGERPRINT,
        FINGERPRINT,
    ]
    # Credentials live in data only; dry run is on at first setup.
    assert result["options"] == {
        "dry_run": True,
        "presence_override": "auto",
        "away_after_minutes": 10,
    }
    services.google.return_value.async_check_key.assert_awaited_once()
    services.here.return_value.async_check_key.assert_awaited_once()


@pytest.mark.usefixtures("mock_setup_entry")
async def test_wizard_with_opnsense_only_and_no_keys(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """A screen for a service that was not chosen is skipped, and Travel time keys are optional."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _submit(hass, result, HOME)
    result = await _submit(hass, result, {"use_omada": False, "use_opnsense": True})
    assert result["step_id"] == "opnsense"
    result = await _submit(hass, result, OPNSENSE)
    result = await _submit(hass, result, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert "omada" not in result["data"]
    assert result["data"]["travel_time"] == {}
    services.omada.assert_not_called()


@pytest.mark.usefixtures("mock_setup_entry")
async def test_wizard_with_omada_only(hass: HomeAssistant, services: SimpleNamespace) -> None:
    """Omada alone goes straight to Travel time."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _submit(hass, result, HOME)
    result = await _submit(hass, result, {"use_omada": True, "use_opnsense": False})
    result = await _submit(
        hass,
        result,
        {k: v for k, v in OMADA.items() if k != "api_key"}
        | {
            "client_id": "cid",
            "client_secret": "csecret",
            CONF_PORT: 8043,
        },
    )
    assert result["step_id"] == "travel_time"
    result = await _submit(hass, result, {})
    assert result["data"]["omada"]["client_id"] == "cid"
    assert result["data"]["omada"][CONF_PORT] == 8043
    assert "api_key" not in result["data"]["omada"]


async def test_wizard_refuses_no_network_source(hass: HomeAssistant) -> None:
    """Network needs Omada or OPNsense."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _submit(hass, result, HOME)
    result = await _submit(hass, result, {"use_omada": False, "use_opnsense": False})
    assert result["step_id"] == "network"
    assert result["errors"] == {"base": "no_network_source"}


async def test_home_is_validated(hass: HomeAssistant) -> None:
    """A latitude off the globe is refused by the form."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    with pytest.raises(Exception, match=r"(?i)latitude|invalid|range"):
        await _submit(hass, result, {CONF_LATITUDE: 91, CONF_LONGITUDE: 0})


async def test_one_entry_only(hass: HomeAssistant) -> None:
    """A second entry is refused."""
    _entry().add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


# --- Errors on each tested screen ---------------------------------------------

CONNECTION_ERRORS = [
    pytest.param(PresenceArrivalConnectionError, "cannot_connect", id="cannot_connect"),
    pytest.param(PresenceArrivalAuthError, "invalid_auth", id="invalid_auth"),
    pytest.param(PresenceArrivalDataError, "invalid_response", id="invalid_response"),
    pytest.param(ValueError, "unknown", id="unknown"),
]


@pytest.mark.parametrize(("side_effect", "error"), CONNECTION_ERRORS)
async def test_omada_errors_recover(
    hass: HomeAssistant, services: SimpleNamespace, side_effect: type[Exception], error: str
) -> None:
    """Each failure shows on the Omada form, and the form goes on once Omada answers."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _submit(hass, result, HOME)
    result = await _submit(hass, result, {"use_omada": True, "use_opnsense": False})
    services.omada.return_value.async_get_clients.side_effect = side_effect
    result = await _submit(hass, result, OMADA)
    assert (result["step_id"], result["errors"]) == ("omada", {"base": error})

    services.omada.return_value.async_get_clients.side_effect = None
    result = await _submit(hass, result, OMADA)
    assert result["step_id"] == "travel_time"


@pytest.mark.parametrize(("side_effect", "error"), CONNECTION_ERRORS)
async def test_opnsense_errors_recover(
    hass: HomeAssistant, services: SimpleNamespace, side_effect: type[Exception], error: str
) -> None:
    """Each failure shows on the OPNsense form, and the form goes on once it answers."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _submit(hass, result, HOME)
    result = await _submit(hass, result, {"use_omada": False, "use_opnsense": True})
    services.opnsense.return_value.async_get_arp.side_effect = side_effect
    result = await _submit(hass, result, OPNSENSE)
    assert (result["step_id"], result["errors"]) == ("opnsense", {"base": error})

    services.opnsense.return_value.async_get_arp.side_effect = None
    result = await _submit(hass, result, OPNSENSE)
    assert result["step_id"] == "travel_time"


@pytest.mark.parametrize(
    ("side_effect", "error"),
    [
        pytest.param(TravelTimeAuthError, "invalid_auth", id="invalid_auth"),
        pytest.param(TravelTimeApiNotEnabledError, "api_not_enabled", id="api_not_enabled"),
        pytest.param(TravelTimeRateLimitedError, "rate_limited", id="rate_limited"),
        pytest.param(PresenceArrivalConnectionError, "cannot_connect", id="cannot_connect"),
        pytest.param(ValueError, "unknown", id="unknown"),
    ],
)
@pytest.mark.parametrize(
    ("key", "client"), [("google_api_key", "google"), ("here_api_key", "here")]
)
async def test_travel_time_errors_name_the_key(
    hass: HomeAssistant,
    services: SimpleNamespace,
    key: str,
    client: str,
    side_effect: type[Exception],
    error: str,
) -> None:
    """A bad key is flagged on its own field, and the form recovers."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _submit(hass, result, HOME)
    result = await _submit(hass, result, {"use_omada": False, "use_opnsense": True})
    result = await _submit(hass, result, OPNSENSE)
    getattr(services, client).return_value.async_check_key.side_effect = side_effect
    result = await _submit(hass, result, KEYS)
    assert (result["step_id"], result["errors"]) == ("travel_time", {key: error})

    getattr(services, client).return_value.async_check_key.side_effect = None
    result = await _submit(hass, result, KEYS)
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(
    ("step", "extra"),
    [("omada", OMADA), ("opnsense", OPNSENSE)],
)
@pytest.mark.parametrize(
    ("host", "error"),
    [
        ("http://omada.example.test", "http_refused"),
        ("HTTP://omada.example.test", "http_refused"),
        ("https://omada.example.test", "invalid_host"),
        ("omada.example.test/path", "invalid_host"),
        ("omada example", "invalid_host"),
        ("   ", "invalid_host"),
    ],
)
async def test_http_and_other_bad_addresses_are_refused(
    hass: HomeAssistant,
    services: SimpleNamespace,
    step: str,
    extra: dict,
    host: str,
    error: str,
) -> None:
    """`http://` is refused by name; other schemes, paths and spaces are invalid hosts. Nothing is sent."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _submit(hass, result, HOME)
    result = await _submit(
        hass, result, {"use_omada": step == "omada", "use_opnsense": step == "opnsense"}
    )
    result = await _submit(hass, result, extra | {CONF_HOST: host})
    assert (result["step_id"], result["errors"]) == (step, {CONF_HOST: error})
    services.transport.assert_not_called()


def test_host_error() -> None:
    """A bare hostname or IP is fine."""
    assert host_error("192.0.2.1") is None
    assert host_error("router.example.test") is None
    assert host_error("http://192.0.2.1") == "http_refused"


@pytest.mark.parametrize(
    ("creds", "error"),
    [
        ({}, "credentials_missing"),
        ({"client_id": "only-id"}, "credentials_missing"),
        ({"api_key": "k", "client_id": "i", "client_secret": "s"}, "credentials_both"),
    ],
)
async def test_omada_needs_one_credential_mode(
    hass: HomeAssistant, services: SimpleNamespace, creds: dict, error: str
) -> None:
    """An API key, or a client ID with its secret: exactly one."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _submit(hass, result, HOME)
    result = await _submit(hass, result, {"use_omada": True, "use_opnsense": False})
    base = {k: v for k, v in OMADA.items() if k != "api_key"}
    result = await _submit(hass, result, base | creds)
    assert result["errors"] == {"base": error}
    services.omada.assert_not_called()


async def test_opnsense_needs_key_and_secret(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """A key without its secret is refused before anything is sent."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _submit(hass, result, HOME)
    result = await _submit(hass, result, {"use_omada": False, "use_opnsense": True})
    result = await _submit(hass, result, {CONF_HOST: "fw.example.test", "api_key": "k"})
    assert result["errors"] == {"base": "credentials_missing"}


def _form_steps(node: object, path: str = "") -> Generator[tuple[str, dict]]:
    if isinstance(node, dict):
        if isinstance(node.get("data"), dict):
            yield path, node
        for key, value in node.items():
            yield from _form_steps(value, f"{path}/{key}")


def test_every_form_field_has_a_one_sentence_description() -> None:
    """Each field of each form has a label and a description of one sentence."""
    strings = json.loads(
        (
            Path(__file__).parents[1] / "custom_components/presence_arrival/translations/en.json"
        ).read_text()
    )
    steps = dict(_form_steps(strings))
    assert {"/config/step/network", "/config/step/reauth_here"} <= steps.keys()
    for path, step in steps.items():
        descriptions = step.get("data_description", {})
        assert descriptions.keys() == step["data"].keys(), path
        for field, text in descriptions.items():
            body = text.rstrip(".")
            assert text.endswith(".") and ". " not in body, f"{path}/{field}: {text}"


def test_secret_fields_are_masked() -> None:
    """Every credential field is a password selector; none is plain text."""
    for schema in (OMADA_SCHEMA, OPNSENSE_SCHEMA, TRAVEL_TIME_SCHEMA):
        for marker, selector in schema.schema.items():
            key = str(marker)
            if key in SECRET_KEYS:
                assert selector.config["type"] == "password", key
    assert {
        "api_key",
        "api_secret",
        "client_secret",
        "google_api_key",
        "here_api_key",
    } <= SECRET_KEYS


async def test_secrets_are_not_put_back_in_a_form(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """Reconfigure shows the saved host, never the saved key."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await _submit(hass, result, {"next_step_id": "reconfigure_omada"})
    suggested = {
        str(k): k.description["suggested_value"]
        for k in result["data_schema"].schema
        if k.description and "suggested_value" in k.description
    }
    assert suggested[CONF_HOST] == OMADA[CONF_HOST]
    assert not set(suggested) & {"api_key", "client_secret", "fingerprint"}


# --- Residents -----------------------------------------------------------------


async def _resident_flow(hass: HomeAssistant, entry: MockConfigEntry) -> dict:
    return await hass.config_entries.subentries.async_init(
        (entry.entry_id, "resident"), context={"source": SOURCE_USER}
    )


def _options(result: dict) -> list[dict]:
    selector = next(v for k, v in result["data_schema"].schema.items() if str(k) == "phone_mac")
    return selector.config["options"]


@pytest.mark.usefixtures("mock_setup_entry")
async def test_add_resident_picks_a_phone_from_omadas_list(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """Omada's clients are offered, online first; the MAC and hostname are stored."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _resident_flow(hass, entry)
    assert result["type"] is FlowResultType.FORM
    assert [o["label"] for o in _options(result)] == [
        "alex-phone (aa:bb:cc:dd:ee:ff, online)",
        "11:22:33:44:55:66",
    ]
    assert [o["value"] for o in _options(result)] == [PHONE, "11:22:33:44:55:66"]

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "person": PERSON,
            "tracker": TRACKER,
            "phone_mac": PHONE,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        "person": PERSON,
        "tracker": TRACKER,
        "phone_mac": PHONE,
        "phone_hostname": "alex-phone",
    }
    (subentry,) = entry.subentries.values()
    assert subentry.unique_id == PERSON


@pytest.mark.usefixtures("mock_setup_entry")
async def test_add_resident_with_typed_mac_and_with_none(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """A typed MAC is normalised; no phone at all is allowed."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _resident_flow(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"person": PERSON, "tracker": TRACKER, "phone_mac": "AA-BB-CC-DD-EE-FF"},
    )
    assert result["data"]["phone_mac"] == PHONE

    result = await _resident_flow(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"person": "person.sam", "tracker": "device_tracker.sam_phone"}
    )
    assert result["data"] == {"person": "person.sam", "tracker": "device_tracker.sam_phone"}


@pytest.mark.usefixtures("mock_setup_entry")
async def test_add_resident_errors(hass: HomeAssistant, services: SimpleNamespace) -> None:
    """A malformed MAC, and a person who is already a Resident, show on their fields."""
    entry = _entry(
        subentries_data=[
            ConfigSubentryData(
                data={"person": PERSON, "tracker": TRACKER},
                subentry_type="resident",
                title="Alex",
                unique_id=PERSON,
            )
        ]
    )
    entry.add_to_hass(hass)
    result = await _resident_flow(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"person": PERSON, "tracker": TRACKER, "phone_mac": "not-a-mac"}
    )
    assert result["errors"] == {"phone_mac": "invalid_mac", "person": "already_resident"}


@pytest.mark.usefixtures("mock_setup_entry")
async def test_resident_options_survive_omada_failing(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """When Omada does not answer, the phone can still be typed."""
    services.omada.return_value.async_get_clients.side_effect = PresenceArrivalConnectionError
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _resident_flow(hass, entry)
    assert _options(result) == []


NEW_PHONE = "02:00:5e:00:53:03"


@pytest.mark.parametrize(
    ("picked", "typed", "stored"),
    [
        (NEW_PHONE, "alex-phone", "alex-new-phone"),  # Omada's name for the new phone
        ("11:22:33:44:55:66", "alex-phone", None),  # Omada has none: the old one goes
        (NEW_PHONE, "my-name-for-it", "my-name-for-it"),  # edited by hand: kept
        (PHONE, "alex-phone", "alex-phone"),  # same phone: unchanged
    ],
)
@pytest.mark.usefixtures("mock_setup_entry")
async def test_editing_a_resident_to_another_phone_takes_its_hostname(
    hass: HomeAssistant,
    services: SimpleNamespace,
    picked: str,
    typed: str,
    stored: str | None,
) -> None:
    """The edit form pre-fills the old hostname; picking another phone replaces it."""
    services.omada.return_value.async_get_clients.return_value = [
        OmadaClientEntry(mac=PHONE, active=False, hostname="alex-phone"),
        OmadaClientEntry(mac=NEW_PHONE, active=True, hostname="alex-new-phone"),
        OmadaClientEntry(mac="11:22:33:44:55:66", active=False),
    ]
    old = {"person": PERSON, "tracker": TRACKER, "phone_mac": PHONE, "phone_hostname": "alex-phone"}
    entry = _entry(
        subentries_data=[
            ConfigSubentryData(data=old, subentry_type="resident", title="Alex", unique_id=PERSON)
        ]
    )
    entry.add_to_hass(hass)
    (subentry_id,) = entry.subentries
    result = await entry.start_subentry_reconfigure_flow(hass, subentry_id)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"person": PERSON, "tracker": TRACKER, "phone_mac": picked, "phone_hostname": typed},
    )

    assert result["reason"] == "reconfigure_successful"
    expected = {"person": PERSON, "tracker": TRACKER, "phone_mac": picked}
    if stored is not None:
        expected["phone_hostname"] = stored
    assert entry.subentries[subentry_id].data == expected


@pytest.mark.usefixtures("mock_setup_entry")
async def test_edit_and_remove_resident(hass: HomeAssistant, services: SimpleNamespace) -> None:
    """A Resident's phone is edited in place (the person is kept unique), then the Resident is removed."""
    entry = _entry(
        subentries_data=[
            ConfigSubentryData(
                data={"person": PERSON, "tracker": TRACKER, "phone_mac": PHONE},
                subentry_type="resident",
                title="Alex",
                unique_id=PERSON,
            )
        ]
    )
    entry.add_to_hass(hass)
    (subentry_id,) = entry.subentries
    result = await entry.start_subentry_reconfigure_flow(hass, subentry_id)
    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "reconfigure")
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"person": PERSON, "tracker": TRACKER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.subentries[subentry_id].data == {"person": PERSON, "tracker": TRACKER}

    assert hass.config_entries.async_remove_subentry(entry, subentry_id)
    assert not entry.subentries


# --- Configure ---------------------------------------------------------------------


async def test_configure_has_everyday_settings_and_a_collapsed_advanced(
    hass: HomeAssistant,
) -> None:
    """Dry run and the Presence override up front; the rest in a collapsed section; saved flat."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    keys = {str(k): k for k in result["data_schema"].schema}
    assert {"dry_run", "presence_override", "advanced"} == set(keys)
    assert result["data_schema"].schema[keys["advanced"]].options["collapsed"] is True

    with patch("custom_components.presence_arrival.async_setup_entry", return_value=True):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                "dry_run": False,
                "presence_override": "away",
                "advanced": {"away_after_minutes": 20},
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        "dry_run": False,
        "presence_override": "away",
        "away_after_minutes": 20,
    }
    assert entry.options == result["data"]
    # No credential ever lands in the options.
    assert not set(entry.options) & SECRET_KEYS


# --- Reconfigure --------------------------------------------------------------------


async def test_reconfigure_is_a_menu(hass: HomeAssistant, services: SimpleNamespace) -> None:
    """Reconfigure offers each part by name."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == [
        "reconfigure_home",
        "reconfigure_omada",
        "reconfigure_opnsense",
        "reconfigure_travel_time",
    ]


async def _reconfigure(hass: HomeAssistant, entry: MockConfigEntry, step: str) -> dict:
    result = await entry.start_reconfigure_flow(hass)
    return await _submit(hass, result, {"next_step_id": step})


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reconfigure_home(hass: HomeAssistant, services: SimpleNamespace) -> None:
    """The house moves; nothing else changes."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _reconfigure(hass, entry, "reconfigure_home")
    result = await _submit(hass, result, {CONF_LATITUDE: 52.0, CONF_LONGITUDE: -1.0})
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["home"] == {CONF_LATITUDE: 52.0, CONF_LONGITUDE: -1.0}
    assert entry.data["omada"]["api_key"] == OMADA["api_key"]


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reconfigure_omada_keeps_blank_credentials_and_records_a_new_certificate(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """A new host is tested; empty credential fields keep the saved ones."""
    _certificate_is(services.transport, NEW_FINGERPRINT)
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _reconfigure(hass, entry, "reconfigure_omada")
    new = {k: v for k, v in OMADA.items() if k != "api_key"} | {CONF_HOST: "omada2.example.test"}
    result = await _submit(hass, result, new)
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["omada"][CONF_HOST] == "omada2.example.test"
    assert entry.data["omada"]["api_key"] == OMADA["api_key"]
    assert entry.data["omada"]["fingerprint"] == NEW_FINGERPRINT
    assert entry.data["opnsense"]["api_key"] == OPNSENSE["api_key"]
    # A new host has no saved pin: the credential goes only to the certificate just read.
    assert _credentialed(services.transport)[-1]["known_fingerprint"] == NEW_FINGERPRINT


async def test_reconfigure_refuses_http_and_shows_errors(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """The same checks as setup, on the same screens."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _reconfigure(hass, entry, "reconfigure_opnsense")
    result = await _submit(hass, result, OPNSENSE | {CONF_HOST: "http://fw.example.test"})
    assert result["errors"] == {CONF_HOST: "http_refused"}
    services.opnsense.return_value.async_get_arp.side_effect = PresenceArrivalAuthError
    result = await _submit(hass, result, OPNSENSE)
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data["opnsense"][CONF_HOST] == OPNSENSE[CONF_HOST]


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reconfigure_travel_time(hass: HomeAssistant, services: SimpleNamespace) -> None:
    """A new Google key replaces the old; HERE's stays."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _reconfigure(hass, entry, "reconfigure_travel_time")
    result = await _submit(hass, result, {"google_api_key": "new-google"})
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["travel_time"] == {
        "google_api_key": "new-google",
        "here_api_key": "here-secret",
    }
    services.here.return_value.async_check_key.assert_not_awaited()


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reconfigure_opnsense(hass: HomeAssistant, services: SimpleNamespace) -> None:
    """New OPNsense settings are tested and saved."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _reconfigure(hass, entry, "reconfigure_opnsense")
    result = await _submit(
        hass, result, OPNSENSE | {"api_key": "new-key", "api_secret": "new-secret"}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data["opnsense"]["api_key"] == "new-key"


# --- Reauth: only the credential that failed ------------------------------------


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reauth_omada_asks_only_for_its_credential(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """The form has the credential fields alone; the rest of the entry is untouched."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass, context={"credential": "omada"})
    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "reauth_omada")
    assert {str(k) for k in result["data_schema"].schema} == {
        "api_key",
        "client_id",
        "client_secret",
    }

    services.omada.return_value.async_get_clients.side_effect = PresenceArrivalAuthError
    result = await _submit(hass, result, {"api_key": "still-bad"})
    assert result["errors"] == {"base": "invalid_auth"}
    services.omada.return_value.async_get_clients.side_effect = None
    result = await _submit(hass, result, {"client_id": "cid", "client_secret": "csecret"})
    assert result["reason"] == "reauth_successful"
    assert entry.data["omada"]["client_id"] == "cid"
    assert "api_key" not in entry.data["omada"]
    assert entry.data["omada"][CONF_HOST] == OMADA[CONF_HOST]
    assert entry.data["opnsense"]["api_key"] == OPNSENSE["api_key"]


async def test_reauth_meets_a_new_certificate_and_sends_nothing(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """The handshake shows a certificate other than the saved one: no credential goes out."""
    _certificate_is(services.transport, NEW_FINGERPRINT)
    entry = _entry()
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass, context={"credential": "omada"})
    result = await _submit(hass, result, {"api_key": "new-key"})

    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "reauth_omada")
    assert result["errors"] == {"base": "certificate_changed"}
    assert _credentialed(services.transport) == []  # no transport for the key was built
    services.omada.assert_not_called()
    assert entry.data["omada"] == OMADA | {"fingerprint": FINGERPRINT}
    # The certificate_changed repair offers to trust the new one; the source is not stopped.
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "certificate_changed_omada")
    assert issue is not None
    assert issue.data["fingerprint"] == NEW_FINGERPRINT


async def test_reauth_pins_the_credentialed_request_to_the_saved_certificate(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """The handshake matched, but the request carrying the key met another certificate.

    The request is pinned, so the TLS handshake refuses it before the key is
    sent (the transport's own tests show this against a real TLS server).
    """
    services.omada.return_value.async_get_clients.side_effect = PresenceArrivalCertificateError
    entry = _entry()
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass, context={"credential": "omada"})
    result = await _submit(hass, result, {"api_key": "new-key"})

    assert result["errors"] == {"base": "certificate_changed"}
    (pinned,) = _credentialed(services.transport)
    assert pinned["known_fingerprint"] == FINGERPRINT
    assert services.omada.call_args.args[0] is services.transport.return_value
    services.omada.return_value.async_get_clients.assert_awaited_once()
    assert entry.data["omada"] == OMADA | {"fingerprint": FINGERPRINT}


async def test_reauth_opnsense_meets_a_new_certificate_and_sends_nothing(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """The same pin for OPNsense's key and secret."""
    _certificate_is(services.transport, NEW_FINGERPRINT)
    entry = _entry()
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass, context={"credential": "opnsense"})
    result = await _submit(hass, result, {"api_key": "new-key", "api_secret": "new-secret"})

    assert result["errors"] == {"base": "certificate_changed"}
    assert _credentialed(services.transport) == []
    services.opnsense.assert_not_called()
    assert entry.data["opnsense"] == OPNSENSE | {"fingerprint": FINGERPRINT}
    assert ir.async_get(hass).async_get_issue(DOMAIN, "certificate_changed_opnsense")


async def test_reconfigure_same_host_pins_the_credentialed_request(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """Keeping the host keeps the pin: the request with the new key refuses another certificate."""
    services.opnsense.return_value.async_get_arp.side_effect = PresenceArrivalCertificateError
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _reconfigure(hass, entry, "reconfigure_opnsense")
    result = await _submit(hass, result, OPNSENSE | {"api_key": "new-key", "api_secret": "new"})

    assert result["errors"] == {"base": "certificate_changed"}
    (pinned,) = _credentialed(services.transport)
    assert pinned["known_fingerprint"] == FINGERPRINT
    assert entry.data["opnsense"] == OPNSENSE | {"fingerprint": FINGERPRINT}


async def test_reconfigure_same_host_meets_a_new_certificate_and_sends_nothing(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """Typing 443 for a saved default port is the same address: the pin holds."""
    _certificate_is(services.transport, NEW_FINGERPRINT)
    entry = _entry()
    entry.add_to_hass(hass)
    result = await _reconfigure(hass, entry, "reconfigure_opnsense")
    result = await _submit(
        hass, result, OPNSENSE | {CONF_PORT: 443, "api_key": "new-key", "api_secret": "new"}
    )

    assert result["errors"] == {"base": "certificate_changed"}
    assert _credentialed(services.transport) == []
    services.opnsense.assert_not_called()
    assert entry.data["opnsense"] == OPNSENSE | {"fingerprint": FINGERPRINT}
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "certificate_changed_opnsense")
    assert issue is not None
    assert issue.data["fingerprint"] == NEW_FINGERPRINT


async def test_an_unreadable_certificate_is_not_a_match(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """When the certificate cannot be read, nothing is sent and nothing is saved."""
    services.transport.return_value.async_read_fingerprint.side_effect = (
        PresenceArrivalConnectionError
    )
    entry = _entry()
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass, context={"credential": "omada"})
    result = await _submit(hass, result, {"api_key": "new-key"})

    assert result["errors"] == {"base": "cannot_connect"}
    services.omada.assert_not_called()
    assert entry.data["omada"] == OMADA | {"fingerprint": FINGERPRINT}


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reauth_opnsense(hass: HomeAssistant, services: SimpleNamespace) -> None:
    """Only OPNsense's key and secret are asked for, and tested."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass, context={"credential": "opnsense"})
    assert result["step_id"] == "reauth_opnsense"
    result = await _submit(hass, result, {"api_key": "k2"})
    assert result["errors"] == {"base": "credentials_missing"}
    result = await _submit(hass, result, {"api_key": "k2", "api_secret": "s2"})
    assert result["reason"] == "reauth_successful"
    assert (entry.data["opnsense"]["api_key"], entry.data["opnsense"]["api_secret"]) == ("k2", "s2")
    assert entry.data["opnsense"][CONF_HOST] == OPNSENSE[CONF_HOST]


@pytest.mark.parametrize(
    ("credential", "field", "other"),
    [("google", "google_api_key", "here_api_key"), ("here", "here_api_key", "google_api_key")],
)
@pytest.mark.usefixtures("mock_setup_entry")
async def test_reauth_travel_time_key(
    hass: HomeAssistant, services: SimpleNamespace, credential: str, field: str, other: str
) -> None:
    """The one rejected key is asked for and tested; the other key is kept."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass, context={"credential": credential})
    assert result["step_id"] == f"reauth_{credential}"
    assert {str(k) for k in result["data_schema"].schema} == {field}
    result = await _submit(hass, result, {})
    assert result["errors"] == {"base": "credentials_missing"}
    getattr(services, credential).return_value.async_check_key.side_effect = TravelTimeAuthError
    result = await _submit(hass, result, {field: "bad"})
    assert result["errors"] == {field: "invalid_auth"}
    getattr(services, credential).return_value.async_check_key.side_effect = None
    result = await _submit(hass, result, {field: "good"})
    assert result["reason"] == "reauth_successful"
    assert entry.data["travel_time"][field] == "good"
    assert entry.data["travel_time"][other] == KEYS[other]


async def test_reauth_without_a_known_credential_aborts(hass: HomeAssistant) -> None:
    """Reauth never guesses which credential to ask for."""
    entry = _entry()
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unknown_credential"


# --- Repairs -------------------------------------------------------------------------


def _issue(hass: HomeAssistant, issue_id: str) -> ir.IssueEntry:
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    return issue


async def test_repairs_hold_no_key_mac_hostname_or_location(hass: HomeAssistant) -> None:
    """An issue's plain text names the service only; the sensitive part is in no translation text."""
    entry = _entry(
        subentries_data=[
            ConfigSubentryData(
                data={
                    "person": PERSON,
                    "tracker": TRACKER,
                    "phone_mac": PHONE,
                    "phone_hostname": "alex-phone",
                },
                subentry_type="resident",
                title="Alex",
                unique_id=PERSON,
            )
        ]
    )
    entry.add_to_hass(hass)
    (subentry_id,) = entry.subentries
    repairs.async_report_certificate_changed(hass, entry, "omada", NEW_FINGERPRINT)
    repairs.async_report_rejected_credential(hass, entry, "google")
    repairs.async_report_ambiguous_hostname(hass, entry, subentry_id)

    issues = [
        _issue(hass, "certificate_changed_omada"),
        _issue(hass, "credential_rejected_google"),
        _issue(hass, f"hostname_ambiguous_{subentry_id}"),
    ]
    text = " ".join(
        [i.translation_key or "" for i in issues]
        + [v for i in issues for v in (i.translation_placeholders or {}).values()]
    )
    for secret in (
        PHONE,
        "alex-phone",
        NEW_FINGERPRINT,
        "google-secret",
        OMADA["api_key"],
        "51.5",
        PERSON,
    ):
        assert secret not in text
    assert [i.is_fixable for i in issues] == [True, True, False]

    repairs.async_clear(hass, "certificate_changed", "omada")
    assert ir.async_get(hass).async_get_issue(DOMAIN, "certificate_changed_omada") is None


@pytest.mark.usefixtures("mock_setup_entry")
async def test_certificate_repair_trusts_the_new_fingerprint(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """Confirming records the new fingerprint, and nothing else changes."""
    assert await async_setup_component(hass, "repairs", {})
    entry = _entry()
    entry.add_to_hass(hass)
    # Home Assistant finds the repairs platform of a loaded integration only.
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    repairs.async_report_certificate_changed(hass, entry, "omada", NEW_FINGERPRINT)
    manager = repairs_flow_manager(hass)
    result = await manager.async_init(
        DOMAIN, data=None, context={"issue_id": "certificate_changed_omada"}
    )
    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "confirm")
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        result = await manager.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.data["omada"]["fingerprint"] == NEW_FINGERPRINT
    assert entry.data["omada"]["api_key"] == OMADA["api_key"]
    reload.assert_called_once_with(entry.entry_id)


@pytest.mark.usefixtures("mock_setup_entry")
async def test_rejected_credential_repair_starts_reauth_for_that_credential(
    hass: HomeAssistant, services: SimpleNamespace
) -> None:
    """Confirming opens Reauth for the named credential only."""
    assert await async_setup_component(hass, "repairs", {})
    entry = _entry()
    entry.add_to_hass(hass)
    # Home Assistant finds the repairs platform of a loaded integration only.
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    repairs.async_report_rejected_credential(hass, entry, "here")
    manager = repairs_flow_manager(hass)
    result = await manager.async_init(
        DOMAIN, data=None, context={"issue_id": "credential_rejected_here"}
    )
    result = await manager.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    (reauth,) = [
        f for f in hass.config_entries.flow.async_progress() if f["context"]["source"] == "reauth"
    ]
    assert reauth["step_id"] == "reauth_here"
