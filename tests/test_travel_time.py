"""The Google, HERE and Waze travel-time clients.

Google and HERE are faked at the HTTP level (the shared session is mocked);
Waze is faked at `pywaze`, whose own HTTP is not ours. No live calls.
"""

import logging
from collections.abc import Callable
from http import HTTPStatus
from typing import Any
from unittest.mock import AsyncMock, patch

import aiohttp
import httpx
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker
from pywaze.route_calculator import CalcRoutesResponse, WRCError, WRCTimeoutError

from custom_components.presence_arrival.api import (
    PresenceArrivalConnectionError,
    PresenceArrivalDataError,
)
from custom_components.presence_arrival.travel_time import (
    GoogleTravelTimeClient,
    HereTravelTimeClient,
    TravelMode,
    TravelTimeApiNotEnabledError,
    TravelTimeAuthError,
    TravelTimeRateLimitedError,
    TravelTimeUnsupportedModeError,
    WazeTravelTimeClient,
)

KEY = "KEY-REDACTED-0000"
HOME = (51.5007, -0.1246)  # documentation-grade points, not a real home
WORK = (51.5033, -0.1195)
GOOGLE_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
HERE_URL = "https://router.hereapi.com/v8/routes"
JSON = {"Content-Type": "application/json"}  # the HERE library insists on it


def google(hass: HomeAssistant) -> GoogleTravelTimeClient:
    return GoogleTravelTimeClient(async_get_clientsession(hass), KEY)


def here(hass: HomeAssistant) -> HereTravelTimeClient:
    return HereTravelTimeClient(async_get_clientsession(hass), KEY)


def google_error(
    status: HTTPStatus, google_status: str, reason: str | None = None
) -> dict[str, Any]:
    details = [{"reason": reason}] if reason else []
    return {
        "error": {
            "code": int(status),
            "message": "Refused",
            "status": google_status,
            "details": details,
        }
    }


def here_route(*durations: int) -> dict[str, Any]:
    sections = [{"summary": {"duration": d, "length": 100}} for d in durations]
    return {"routes": [{"id": "route-0001", "sections": sections}]}


GOOGLE_BAD_KEY = (
    HTTPStatus.BAD_REQUEST,
    google_error(HTTPStatus.BAD_REQUEST, "INVALID_ARGUMENT", "API_KEY_INVALID"),
)
GOOGLE_NOT_ENABLED = (
    HTTPStatus.FORBIDDEN,
    google_error(HTTPStatus.FORBIDDEN, "PERMISSION_DENIED", "SERVICE_DISABLED"),
)
GOOGLE_RATE_LIMITED = (
    HTTPStatus.TOO_MANY_REQUESTS,
    google_error(HTTPStatus.TOO_MANY_REQUESTS, "RESOURCE_EXHAUSTED"),
)
HERE_BAD_KEY = (HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized", "error_description": "bad key"})
HERE_NOT_ENABLED = (HTTPStatus.FORBIDDEN, {"error": "Forbidden", "error_description": "no"})
HERE_RATE_LIMITED = (
    HTTPStatus.TOO_MANY_REQUESTS,
    {"error": "Too Many Requests", "error_description": "slow down"},
)


# Seconds to arrive, per Travel mode


@pytest.mark.parametrize(
    ("mode", "google_mode"),
    [
        (TravelMode.WALKING, "WALK"),
        (TravelMode.CYCLING, "BICYCLE"),
        (TravelMode.DRIVING, "DRIVE"),
    ],
)
async def test_google_seconds_for_each_mode(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mode: TravelMode, google_mode: str
) -> None:
    aioclient_mock.post(GOOGLE_URL, json={"routes": [{"duration": "581.4s"}]})
    assert await google(hass).async_get_travel_time(HOME, WORK, mode) == 581
    sent = aioclient_mock.mock_calls[0][2]
    assert sent["travelMode"] == google_mode
    assert ("routingPreference" in sent) is (mode is TravelMode.DRIVING)


@pytest.mark.parametrize(
    ("mode", "here_mode"),
    [
        (TravelMode.WALKING, "pedestrian"),
        (TravelMode.CYCLING, "bicycle"),
        (TravelMode.DRIVING, "car"),
    ],
)
async def test_here_seconds_for_each_mode(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mode: TravelMode, here_mode: str
) -> None:
    aioclient_mock.get(HERE_URL, json=here_route(300, 281), headers=JSON)
    assert await here(hass).async_get_travel_time(HOME, WORK, mode) == 581
    assert aioclient_mock.mock_calls[0][1].query["transportMode"] == here_mode


async def test_waze_seconds_for_driving() -> None:
    routes = [CalcRoutesResponse(duration=9.7, distance=3.2, name="A", street_names=[])]
    with patch(
        "custom_components.presence_arrival.travel_time.WazeRouteCalculator", autospec=True
    ) as calculator:
        calculator.return_value.calc_routes = AsyncMock(return_value=routes)
        assert await WazeTravelTimeClient().async_get_travel_time(HOME, WORK) == 582


@pytest.mark.parametrize("mode", [TravelMode.WALKING, TravelMode.CYCLING])
async def test_waze_drives_only(mode: TravelMode) -> None:
    with (
        patch(
            "custom_components.presence_arrival.travel_time.WazeRouteCalculator", autospec=True
        ) as calculator,
        pytest.raises(TravelTimeUnsupportedModeError),
    ):
        await WazeTravelTimeClient().async_get_travel_time(HOME, WORK, mode)
    calculator.return_value.calc_routes.assert_not_called()


# Typed errors


def mock_google(mocker: AiohttpClientMocker, reply: tuple[HTTPStatus, dict[str, Any]]) -> None:
    mocker.post(GOOGLE_URL, status=reply[0], json=reply[1])


def mock_here(mocker: AiohttpClientMocker, reply: tuple[HTTPStatus, dict[str, Any]]) -> None:
    mocker.get(HERE_URL, status=reply[0], json=reply[1], headers=JSON)


ERRORS = [
    pytest.param(GOOGLE_BAD_KEY, mock_google, google, TravelTimeAuthError, id="google-bad-key"),
    pytest.param(
        GOOGLE_NOT_ENABLED, mock_google, google, TravelTimeApiNotEnabledError, id="google-not-on"
    ),
    pytest.param(
        GOOGLE_RATE_LIMITED, mock_google, google, TravelTimeRateLimitedError, id="google-rate"
    ),
    pytest.param(HERE_BAD_KEY, mock_here, here, TravelTimeAuthError, id="here-bad-key"),
    pytest.param(HERE_NOT_ENABLED, mock_here, here, TravelTimeApiNotEnabledError, id="here-not-on"),
    pytest.param(HERE_RATE_LIMITED, mock_here, here, TravelTimeRateLimitedError, id="here-rate"),
]


@pytest.mark.parametrize(("reply", "mock", "make", "error"), ERRORS)
async def test_errors_are_told_apart(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    reply: tuple[HTTPStatus, dict[str, Any]],
    mock: Callable[..., None],
    make: Callable[[HomeAssistant], Any],
    error: type[Exception],
) -> None:
    mock(aioclient_mock, reply)
    with pytest.raises(error) as raised:
        await make(hass).async_get_travel_time(HOME, WORK)
    assert type(raised.value) is error


@pytest.mark.parametrize(
    ("mock", "make", "url"),
    [
        pytest.param(mock_google, google, GOOGLE_URL, id="google"),
        pytest.param(mock_here, here, HERE_URL, id="here"),
    ],
)
async def test_unreachable_and_unreadable(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock: Callable[..., None],
    make: Callable[[HomeAssistant], Any],
    url: str,
) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.request("POST" if url == GOOGLE_URL else "GET", url, exc=aiohttp.ClientError())
    with pytest.raises(PresenceArrivalConnectionError):
        await make(hass).async_get_travel_time(HOME, WORK)
    aioclient_mock.clear_requests()
    mock(aioclient_mock, (HTTPStatus.OK, {"routes": []}))
    with pytest.raises(PresenceArrivalDataError):
        await make(hass).async_get_travel_time(HOME, WORK)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (WRCTimeoutError("t"), PresenceArrivalConnectionError),
        (httpx.ConnectError("c"), PresenceArrivalConnectionError),
        (WRCError("anything"), PresenceArrivalDataError),
    ],
)
async def test_waze_errors(error: Exception, expected: type[Exception]) -> None:
    with patch(
        "custom_components.presence_arrival.travel_time.WazeRouteCalculator", autospec=True
    ) as calculator:
        calculator.return_value.calc_routes = AsyncMock(side_effect=error)
        with pytest.raises(expected):
            await WazeTravelTimeClient().async_get_travel_time(HOME, WORK)


# The cheap key check


@pytest.mark.parametrize(
    ("mock", "make", "good", "bad", "not_enabled"),
    [
        pytest.param(
            mock_google,
            google,
            (HTTPStatus.OK, {"routes": [{"duration": "1s"}]}),
            GOOGLE_BAD_KEY,
            GOOGLE_NOT_ENABLED,
            id="google",
        ),
        pytest.param(
            mock_here,
            here,
            (HTTPStatus.OK, here_route(1)),
            HERE_BAD_KEY,
            HERE_NOT_ENABLED,
            id="here",
        ),
    ],
)
async def test_key_check(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    mock: Callable[..., None],
    make: Callable[[HomeAssistant], Any],
    good: tuple[HTTPStatus, dict[str, Any]],
    bad: tuple[HTTPStatus, dict[str, Any]],
    not_enabled: tuple[HTTPStatus, dict[str, Any]],
) -> None:
    mock(aioclient_mock, good)
    await make(hass).async_check_key()
    assert aioclient_mock.call_count == 1  # one route, nothing more

    aioclient_mock.clear_requests()
    mock(aioclient_mock, bad)
    with pytest.raises(TravelTimeAuthError):
        await make(hass).async_check_key()

    aioclient_mock.clear_requests()
    mock(aioclient_mock, not_enabled)
    with pytest.raises(TravelTimeApiNotEnabledError):
        await make(hass).async_check_key()


async def test_google_key_check_asks_for_the_duration_only(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_google(aioclient_mock, (HTTPStatus.OK, {"routes": [{"duration": "1s"}]}))
    await google(hass).async_check_key()
    assert aioclient_mock.mock_calls[0][3]["X-Goog-FieldMask"] == "routes.duration"


# No key in any log line or error message


@pytest.mark.parametrize(("reply", "mock", "make", "error"), ERRORS)
async def test_no_key_in_any_error_or_log_line(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    reply: tuple[HTTPStatus, dict[str, Any]],
    mock: Callable[..., None],
    make: Callable[[HomeAssistant], Any],
    error: type[Exception],
) -> None:
    caplog.set_level(logging.DEBUG)
    mock(aioclient_mock, reply)
    with pytest.raises(error) as raised:
        await make(hass).async_get_travel_time(HOME, WORK)
    assert KEY not in repr(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__
    assert KEY not in caplog.text


async def test_no_key_when_unreachable(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    aioclient_mock.get(HERE_URL, exc=aiohttp.ClientError(f"cannot reach {HERE_URL}?apiKey={KEY}"))
    with pytest.raises(PresenceArrivalConnectionError) as raised:
        await here(hass).async_get_travel_time(HOME, WORK)
    assert KEY not in repr(raised.value)
    assert raised.value.__cause__ is None
    assert KEY not in caplog.text
