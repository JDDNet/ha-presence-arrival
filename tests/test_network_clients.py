"""The Omada and OPNsense clients against replies recorded (and redacted) per endpoint.

No live calls: the shared session is mocked, and every address is an RFC 5737 one.
"""

import json
import logging
from collections.abc import Callable
from http import HTTPStatus
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.presence_arrival.api import (
    PresenceArrivalConnectionError,
    PresenceArrivalDataError,
)
from custom_components.presence_arrival.omada import OmadaClient, OmadaClientEntry
from custom_components.presence_arrival.opnsense import ArpEntry, OpnsenseClient
from custom_components.presence_arrival.transport import (
    PresenceArrivalAuthError,
    SecureTransport,
)

from . import HOST

FIXTURES = Path(__file__).parent / "fixtures"
BASE = f"https://{HOST}"
OMADA = f"{BASE}/openapi"
CONTROLLER = "controller-0001"
SECRET = "client-secret-0000"
API_KEY = "AK-REDACTED-0000"
MAC_A = "00:00:5e:00:53:01"
MAC_B = "00:00:5e:00:53:02"


def recorded(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def transport(hass: HomeAssistant, **kwargs: Any) -> SecureTransport:
    return SecureTransport(HOST, async_get_clientsession(hass), **kwargs)


def omada(hass: HomeAssistant, **kwargs: Any) -> OmadaClient:
    kwargs = kwargs or {"client_id": "client-0000", "client_secret": SECRET}
    return OmadaClient(transport(hass), CONTROLLER, "Home", **kwargs)


def mock_omada(aioclient_mock: AiohttpClientMocker, token: str = "omada_token") -> None:
    aioclient_mock.post(f"{OMADA}/authorize/token", json=recorded(token))
    aioclient_mock.get(f"{OMADA}/v1/{CONTROLLER}/sites", json=recorded("omada_sites"))
    aioclient_mock.get(
        f"{OMADA}/v1/{CONTROLLER}/sites/site-0001/clients", json=recorded("omada_clients")
    )


# --- Omada ---------------------------------------------------------------


async def test_omada_client_mode(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_omada(aioclient_mock)
    assert await omada(hass).async_get_clients() == [
        OmadaClientEntry(MAC_A, True, "phone-a"),  # hostName, lower case
        OmadaClientEntry(MAC_B, False, "phone-b"),
    ]
    methods = [call[0] for call in aioclient_mock.mock_calls]
    assert methods == ["POST", "GET", "GET"]  # token, site list, the client list once
    assert aioclient_mock.mock_calls[1][3]["Authorization"] == "AccessToken=AT-REDACTED-0000"


async def test_omada_api_key_mode_sends_no_token_request(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_omada(aioclient_mock)
    assert len(await omada(hass, api_key=API_KEY).async_get_clients()) == 2
    assert all(call[0] == "GET" for call in aioclient_mock.mock_calls)
    assert aioclient_mock.mock_calls[0][3]["Authorization"] == f"Bearer {API_KEY}"


async def test_omada_site_is_looked_up_once(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_omada(aioclient_mock)
    client = omada(hass)
    await client.async_get_clients()
    aioclient_mock.mock_calls.clear()
    await client.async_get_clients()
    assert [call[1].path.rsplit("/", 1)[-1] for call in aioclient_mock.mock_calls] == ["clients"]


async def test_omada_unknown_site(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    mock_omada(aioclient_mock)
    client = OmadaClient(
        transport(hass), CONTROLLER, "Nowhere", client_id="client-0000", client_secret=SECRET
    )
    with pytest.raises(PresenceArrivalDataError):
        await client.async_get_clients()


async def test_omada_bad_credential(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_omada(aioclient_mock, token="omada_token_rejected")
    with pytest.raises(PresenceArrivalAuthError):
        await omada(hass).async_get_clients()


async def test_omada_bad_api_key(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{OMADA}/v1/{CONTROLLER}/sites", status=HTTPStatus.UNAUTHORIZED)
    with pytest.raises(PresenceArrivalAuthError):
        await omada(hass, api_key=API_KEY).async_get_clients()


@pytest.mark.parametrize("code", [-44112, -44114])
async def test_omada_expired_token_is_fetched_again(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, code: int
) -> None:
    aioclient_mock.post(f"{OMADA}/authorize/token", json=recorded("omada_token"))
    aioclient_mock.get(
        f"{OMADA}/v1/{CONTROLLER}/sites/site-0001/clients", json=recorded("omada_clients")
    )
    expired = {**recorded("omada_token_expired"), "errorCode": code}
    sites = recorded("omada_sites")
    replies = iter([expired, sites])

    async def sites_reply(method: str, url: Any, data: Any) -> Any:
        from pytest_homeassistant.test_util.aiohttp import AiohttpClientMockResponse

        return AiohttpClientMockResponse(method, url, json=next(replies))

    aioclient_mock.get(f"{OMADA}/v1/{CONTROLLER}/sites", side_effect=sites_reply)
    assert len(await omada(hass).async_get_clients()) == 2
    assert [call[0] for call in aioclient_mock.mock_calls] == ["POST", "GET", "POST", "GET", "GET"]


async def test_omada_token_still_refused_after_refetch(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_omada(aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{OMADA}/authorize/token", json=recorded("omada_token"))
    aioclient_mock.get(f"{OMADA}/v1/{CONTROLLER}/sites", json=recorded("omada_token_expired"))
    with pytest.raises(PresenceArrivalAuthError):
        await omada(hass).async_get_clients()


async def test_omada_api_key_expired_code_is_a_bad_credential(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{OMADA}/v1/{CONTROLLER}/sites", json=recorded("omada_token_expired"))
    with pytest.raises(PresenceArrivalAuthError):
        await omada(hass, api_key=API_KEY).async_get_clients()


async def test_omada_needs_a_credential(hass: HomeAssistant) -> None:
    with pytest.raises(ValueError, match="API key"):
        OmadaClient(transport(hass), CONTROLLER, "Home", client_id="only-an-id")


@pytest.mark.parametrize(
    "mock",
    [
        pytest.param(
            {"exc": aiohttp.ClientConnectionError("https://192.0.2.10")}, id="unreachable"
        ),
        pytest.param({"exc": TimeoutError()}, id="timeout"),
        pytest.param({"status": HTTPStatus.INTERNAL_SERVER_ERROR}, id="http-error"),
    ],
)
async def test_omada_unreachable(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock: dict[str, Any]
) -> None:
    aioclient_mock.post(f"{OMADA}/authorize/token", **mock)
    with pytest.raises(PresenceArrivalConnectionError) as err:
        await omada(hass).async_get_clients()
    assert HOST not in str(err.value)


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda r: [], id="not-an-object"),
        pytest.param(lambda r: {"msg": "no code"}, id="no-error-code"),
        pytest.param(lambda r: {"errorCode": -1, "msg": "boom"}, id="other-error"),
        pytest.param(lambda r: {"errorCode": 0}, id="no-result"),
        pytest.param(lambda r: _with_row(r, {"mac": "nonsense", "active": True}), id="bad-mac"),
        pytest.param(lambda r: _with_row(r, {"mac": "00-00-5E-00-53-09"}), id="no-active-flag"),
    ],
)
async def test_omada_bad_client_list(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mutate: Callable[[dict[str, Any]], Any],
) -> None:
    mock_omada(aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{OMADA}/authorize/token", json=recorded("omada_token"))
    aioclient_mock.get(f"{OMADA}/v1/{CONTROLLER}/sites", json=recorded("omada_sites"))
    aioclient_mock.get(
        f"{OMADA}/v1/{CONTROLLER}/sites/site-0001/clients", json=mutate(recorded("omada_clients"))
    )
    with pytest.raises(PresenceArrivalDataError):
        await omada(hass).async_get_clients()


def _with_row(reply: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    reply["result"]["data"] = [row]
    reply["result"]["totalRows"] = 1
    return reply


async def test_omada_reads_every_page(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_omada(aioclient_mock)
    aioclient_mock.clear_requests()
    aioclient_mock.post(f"{OMADA}/authorize/token", json=recorded("omada_token"))
    aioclient_mock.get(f"{OMADA}/v1/{CONTROLLER}/sites", json=recorded("omada_sites"))
    first = recorded("omada_clients")
    second = recorded("omada_clients")
    first["result"]["totalRows"] = second["result"]["totalRows"] = 3
    second["result"]["data"] = [{"mac": "00-00-5E-00-53-03", "active": True}]

    async def clients_reply(method: str, url: Any, data: Any) -> Any:
        from pytest_homeassistant.test_util.aiohttp import AiohttpClientMockResponse

        page = second if url.query["page"] == "2" else first
        return AiohttpClientMockResponse(method, url, json=page)

    aioclient_mock.get(
        f"{OMADA}/v1/{CONTROLLER}/sites/site-0001/clients", side_effect=clients_reply
    )
    assert len(await omada(hass).async_get_clients()) == 3


# --- OPNsense ------------------------------------------------------------

ARP = f"{BASE}/api/diagnostics/interface/search_arp"


def opnsense(hass: HomeAssistant, **kwargs: Any) -> OpnsenseClient:
    return OpnsenseClient(transport(hass, **kwargs), "opn-key-0000", "opn-secret-0000")


async def test_opnsense_arp(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(ARP, json=recorded("opnsense_arp"))
    assert await opnsense(hass).async_get_arp() == [
        ArpEntry(MAC_A, False, 1100),
        ArpEntry(MAC_B, True, 0),
    ]


async def test_opnsense_bad_credential(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(ARP, status=HTTPStatus.UNAUTHORIZED)
    with pytest.raises(PresenceArrivalAuthError):
        await opnsense(hass).async_get_arp()


async def test_opnsense_unreachable(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(ARP, exc=aiohttp.ClientConnectionError("https://192.0.2.10"))
    with pytest.raises(PresenceArrivalConnectionError):
        await opnsense(hass).async_get_arp()


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"text": "<html>login</html>"}, id="not-json"),
        pytest.param({"json": {"rows": "none"}}, id="rows-not-a-list"),
        pytest.param({"json": {"rows": ["x"]}}, id="row-not-an-object"),
        pytest.param({"json": {"rows": [{"mac": "bad", "expired": False}]}}, id="bad-mac"),
        pytest.param({"json": {"rows": [{"mac": MAC_A, "expired": "no"}]}}, id="text-expired-flag"),
        pytest.param(
            {"json": {"rows": [{"mac": MAC_A, "expired": False, "expires": "soon"}]}},
            id="text-expiry",
        ),
    ],
)
async def test_opnsense_bad_reply(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, body: dict[str, Any]
) -> None:
    aioclient_mock.get(ARP, **body)
    with pytest.raises(PresenceArrivalDataError):
        await opnsense(hass).async_get_arp()


# --- TLS -----------------------------------------------------------------


async def test_check_certificate_is_on_by_default_and_off_on_request(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(ARP, json=recorded("opnsense_arp"))
    session = async_get_clientsession(hass)
    seen: list[Any] = []
    original = session.request

    def spy(method: str, url: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["ssl"])
        return original(method, url, **kwargs)

    session.request = spy  # type: ignore[method-assign]
    await opnsense(hass).async_get_arp()
    await opnsense(hass, verify_ssl=False).async_get_arp()
    assert seen == [None, False]  # None: aiohttp's default, verified


async def test_https_only_and_invalid_host(hass: HomeAssistant) -> None:
    assert transport(hass).base.scheme == "https"
    with pytest.raises(PresenceArrivalConnectionError):
        SecureTransport("http://bad host", async_get_clientsession(hass))


async def test_changed_certificate_is_reported_and_never_blocks(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    aioclient_mock.get(ARP, json=recorded("opnsense_arp"))
    fingerprints = iter(["aa" * 32, "aa" * 32, "bb" * 32])
    tls = transport(hass, fingerprint_reader=lambda response: next(fingerprints))
    client = OpnsenseClient(tls, "opn-key-0000", "opn-secret-0000")

    await client.async_get_arp()  # the first fingerprint is recorded
    assert tls.fingerprint == "aa" * 32
    assert not tls.fingerprint_changed
    await client.async_get_arp()  # the same one: nothing to report
    assert not tls.fingerprint_changed

    with caplog.at_level(logging.WARNING):
        assert len(await client.async_get_arp()) == 2  # a new one: reported, still answered
    assert tls.fingerprint_changed
    assert tls.fingerprint == "bb" * 32
    assert "certificate has changed" in caplog.text


async def test_a_known_fingerprint_that_differs_is_reported(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(ARP, json=recorded("opnsense_arp"))
    tls = transport(hass, known_fingerprint="aa" * 32, fingerprint_reader=lambda r: "cc" * 32)
    await OpnsenseClient(tls, "k", "s").async_get_arp()
    assert tls.fingerprint_changed


async def test_the_fingerprint_is_read_without_a_credential(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The pre-flight sends nothing but a bare GET, and any answer will do."""
    aioclient_mock.get(f"{BASE}/", status=HTTPStatus.FOUND, text="")
    tls = transport(hass, known_fingerprint="aa" * 32, fingerprint_reader=lambda r: "cc" * 32)
    assert await tls.async_read_fingerprint() == "cc" * 32
    (call,) = aioclient_mock.mock_calls
    assert (call[0], str(call[1])) == ("GET", f"{BASE}/")
    assert call[2] is None and not call[3]  # no body, no headers
    assert tls.fingerprint == "aa" * 32  # reading is not trusting


async def test_the_fingerprint_pre_flight_reports_an_unreachable_host(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(f"{BASE}/", exc=aiohttp.ClientError())
    with pytest.raises(PresenceArrivalConnectionError):
        await transport(hass).async_read_fingerprint()


# --- Logs ----------------------------------------------------------------


async def test_no_secret_or_address_in_any_log_line(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    mock_omada(aioclient_mock)
    aioclient_mock.get(ARP, json=recorded("opnsense_arp"))
    fingerprints = iter(["aa" * 32, "bb" * 32])
    tls = transport(hass, fingerprint_reader=lambda r: next(fingerprints))
    await OpnsenseClient(tls, "opn-key-0000", "opn-secret-0000").async_get_arp()
    await OpnsenseClient(tls, "opn-key-0000", "opn-secret-0000").async_get_arp()
    await omada(hass).async_get_clients()
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{OMADA}/v1/{CONTROLLER}/sites", status=HTTPStatus.UNAUTHORIZED)
    with pytest.raises(PresenceArrivalAuthError):
        await omada(hass, api_key=API_KEY).async_get_clients()

    ours = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("custom_"))
    for sensitive in (
        HOST,
        MAC_A,
        MAC_A.upper(),
        "00-00-5E-00-53-01",
        "phone-a",
        "192.0.2.21",
        SECRET,
        API_KEY,
        "AT-REDACTED-0000",
        "opn-key-0000",
        "opn-secret-0000",
        CONTROLLER,
    ):
        assert sensitive not in ours
