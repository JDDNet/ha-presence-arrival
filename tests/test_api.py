"""The device client against a mocked HTTP session: what it accepts and what it refuses."""

from http import HTTPStatus
from typing import Any

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.presence_arrival.api import (
    PresenceArrivalClient,
    PresenceArrivalConnectionError,
    PresenceArrivalDataError,
    PresenceArrivalStatus,
)

from . import HOST

URL = f"http://{HOST}/api/status"


def client(hass: HomeAssistant) -> PresenceArrivalClient:
    return PresenceArrivalClient(HOST, async_get_clientsession(hass))


async def test_status(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(URL, json={"id": " demo-0001 ", "name": "Demo", "value": 21})
    assert await client(hass).async_get_status() == PresenceArrivalStatus("demo-0001", "Demo", 21.0)


@pytest.mark.parametrize(
    "mock",
    [
        pytest.param({"exc": aiohttp.ClientConnectionError()}, id="unreachable"),
        pytest.param({"exc": TimeoutError()}, id="timeout"),
        pytest.param({"status": HTTPStatus.INTERNAL_SERVER_ERROR}, id="http-error"),
    ],
)
async def test_connection_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, mock: dict[str, Any]
) -> None:
    aioclient_mock.get(URL, **mock)
    with pytest.raises(PresenceArrivalConnectionError):
        await client(hass).async_get_status()


async def test_invalid_host(hass: HomeAssistant) -> None:
    with pytest.raises(PresenceArrivalConnectionError):
        await PresenceArrivalClient(
            "http://bad host", async_get_clientsession(hass)
        ).async_get_status()


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"text": "not json"}, id="not-json"),
        pytest.param({"json": ["a", "list"]}, id="not-an-object"),
        pytest.param({"json": {"id": "", "name": "Demo", "value": 1}}, id="empty-id"),
        pytest.param({"json": {"id": "x", "value": 1}}, id="no-name"),
        pytest.param({"json": {"id": "x", "name": "Demo", "value": "1"}}, id="text-value"),
        pytest.param({"json": {"id": "x", "name": "Demo", "value": True}}, id="bool-value"),
    ],
)
async def test_data_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, body: dict[str, Any]
) -> None:
    aioclient_mock.get(URL, **body)
    with pytest.raises(PresenceArrivalDataError):
        await client(hass).async_get_status()
