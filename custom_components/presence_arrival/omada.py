"""Client for the Omada Open API: which clients the controller sees online.

Client mode exchanges a client ID and secret for an access token (2 hours); API
Key mode sends a fixed key. Error codes -44112 and -44114 (with HTTP 200) mean
the token expired: it is fetched again, once. See docs/research/network-presence-apis.md
in has-heat.
"""

from dataclasses import dataclass
from typing import Any

from .api import PresenceArrivalDataError
from .transport import PresenceArrivalAuthError, SecureTransport, normalize_mac

EXPIRED_TOKEN_CODES = frozenset({-44112, -44114})
PAGE_SIZE = 100
MAX_PAGES = 50


@dataclass(frozen=True, slots=True)
class OmadaClientEntry:
    """A client of the controller."""

    mac: str  # lower case, colon separated
    active: bool  # whether the controller says it is online
    hostname: str | None = None  # lower case, as the controller knows the device


class OmadaClient:
    """Reads the client list of one site of an Omada controller."""

    def __init__(
        self,
        transport: SecureTransport,
        controller_id: str,
        site_name: str,
        *,
        client_id: str | None = None,
        client_secret: str | None = None,
        api_key: str | None = None,
    ) -> None:
        """Use Client mode (`client_id` and `client_secret`) or API Key mode (`api_key`)."""
        if api_key is None and not (client_id and client_secret):
            raise ValueError("Give an API key, or a client ID and secret")
        self._transport = transport
        self._controller_id = controller_id
        self._site_name = site_name
        self._client_id = client_id
        self._client_secret = client_secret
        self._api_key = api_key
        self._token: str | None = None
        self._site_id: str | None = None

    async def async_get_clients(self) -> list[OmadaClientEntry]:
        """Read the site's client list once (all its pages)."""
        if self._site_id is None:
            self._site_id = await self._async_find_site()
        path = f"/openapi/v1/{self._controller_id}/sites/{self._site_id}/clients"
        entries: list[OmadaClientEntry] = []
        for page in range(1, MAX_PAGES + 1):
            result = await self._async_get(path, {"page": page, "pageSize": PAGE_SIZE})
            rows = _rows(result)
            entries.extend(_parse_client(row) for row in rows)
            if not rows or len(entries) >= _total(result):
                break
        return entries

    async def _async_find_site(self) -> str:
        path = f"/openapi/v1/{self._controller_id}/sites"
        for page in range(1, MAX_PAGES + 1):
            result = await self._async_get(path, {"page": page, "pageSize": PAGE_SIZE})
            rows = _rows(result)
            for row in rows:
                if row.get("name") == self._site_name:
                    site_id = row.get("siteId")
                    if not isinstance(site_id, str) or not site_id:
                        raise PresenceArrivalDataError("The site has no ID")
                    return site_id
            if not rows or page * PAGE_SIZE >= _total(result):
                break
        raise PresenceArrivalDataError("The controller has no site of that name")

    async def _async_get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        """GET `path`, fetching a fresh token once if the controller says ours expired."""
        body = await self._async_send(path, params)
        code = _error_code(body)
        if code in EXPIRED_TOKEN_CODES:
            if self._api_key is not None:
                raise PresenceArrivalAuthError("The controller refused the credential")
            self._token = None
            body = await self._async_send(path, params)
            code = _error_code(body)
            if code in EXPIRED_TOKEN_CODES:
                raise PresenceArrivalAuthError("The controller refused the credential")
        return _result(body, code)

    async def _async_send(self, path: str, params: dict[str, Any]) -> Any:
        return await self._transport.request_json(
            "GET", path, params=params, headers=await self._async_headers()
        )

    async def _async_headers(self) -> dict[str, str]:
        if self._api_key is not None:
            return {"Authorization": f"Bearer {self._api_key}"}
        if self._token is None:
            self._token = await self._async_fetch_token()
        return {"Authorization": f"AccessToken={self._token}"}

    async def _async_fetch_token(self) -> str:
        body = await self._transport.request_json(
            "POST",
            "/openapi/authorize/token",
            params={"grant_type": "client_credentials"},
            json={
                "omadacId": self._controller_id,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            },
        )
        code = _error_code(body)
        if code != 0:
            # Any refusal at the token endpoint is a bad credential.
            raise PresenceArrivalAuthError("The controller refused the credential")
        token = _result(body, code).get("accessToken")
        if not isinstance(token, str) or not token:
            raise PresenceArrivalDataError("The controller sent no access token")
        return token


def _error_code(body: Any) -> int:
    if not isinstance(body, dict):
        raise PresenceArrivalDataError("The reply is not a JSON object")
    code = body.get("errorCode")
    if isinstance(code, bool) or not isinstance(code, int):
        raise PresenceArrivalDataError("The reply has no error code")
    return code


def _result(body: dict[str, Any], code: int) -> dict[str, Any]:
    if code != 0:
        raise PresenceArrivalDataError(f"The controller answered with error {code}")
    result = body.get("result")
    if not isinstance(result, dict):
        raise PresenceArrivalDataError("The reply has no result")
    return result


def _rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    rows = result.get("data")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise PresenceArrivalDataError("The reply has no list of rows")
    return rows


def _total(result: dict[str, Any]) -> int:
    total = result.get("totalRows")
    if isinstance(total, bool) or not isinstance(total, int):
        raise PresenceArrivalDataError("The reply has no row total")
    return total


def _parse_client(row: dict[str, Any]) -> OmadaClientEntry:
    active = row.get("active")
    if not isinstance(active, bool):
        raise PresenceArrivalDataError("A client has no online flag")
    raw = row.get("hostName")
    hostname = raw.strip().lower() if isinstance(raw, str) and raw.strip() else None
    return OmadaClientEntry(mac=normalize_mac(row.get("mac")), active=active, hostname=hostname)
