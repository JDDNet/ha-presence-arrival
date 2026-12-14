"""HTTPS plumbing shared by the Omada and OPNsense clients.

Like api.py, nothing here imports Home Assistant. Every failure is one of this
package's own errors, and none of their messages (or log lines) holds a key,
MAC, hostname or IP address: only the kind of failure.
"""

import hashlib
import logging
from collections.abc import Callable
from typing import Any

import aiohttp
from yarl import URL

from .api import PresenceArrivalConnectionError, PresenceArrivalDataError, PresenceArrivalError

_LOGGER = logging.getLogger(__name__)
TIMEOUT = aiohttp.ClientTimeout(total=10)

# Reads the SHA-256 fingerprint of the certificate a response came over, or None.
FingerprintReader = Callable[[aiohttp.ClientResponse], str | None]


class PresenceArrivalAuthError(PresenceArrivalError):
    """The controller refused the credential (a bad or revoked key, secret or token)."""


def read_fingerprint(response: aiohttp.ClientResponse) -> str | None:
    """Return the SHA-256 fingerprint of the server certificate, as lower-case hex."""
    connection = getattr(response, "connection", None)
    transport = getattr(connection, "transport", None)
    ssl_object = transport.get_extra_info("ssl_object") if transport else None
    der = ssl_object.getpeercert(binary_form=True) if ssl_object else None
    return hashlib.sha256(der).hexdigest() if der else None


class SecureTransport:
    """HTTPS only, with optional certificate checking and a recorded fingerprint.

    A changed fingerprint is reported (`fingerprint_changed`, one warning) and
    never blocks a request: the owner decides whether to trust the new one.
    """

    def __init__(
        self,
        host: str,
        session: aiohttp.ClientSession,
        *,
        port: int | None = None,
        verify_ssl: bool = True,
        known_fingerprint: str | None = None,
        fingerprint_reader: FingerprintReader = read_fingerprint,
    ) -> None:
        """Talk to `host` over HTTPS through `session`."""
        self._session = session
        self._verify_ssl = verify_ssl
        self._read_fingerprint = fingerprint_reader
        self.fingerprint = known_fingerprint
        self.fingerprint_changed = False
        try:
            # URL.build refuses a host holding a scheme, path or space.
            self.base = URL.build(scheme="https", host=host, port=port)
        except ValueError as err:
            raise PresenceArrivalConnectionError("Invalid host") from err

    async def request_json(self, method: str, path: str, **kwargs: Any) -> Any:
        """Send a request; return the decoded JSON body.

        An HTTP 401 or 403 raises PresenceArrivalAuthError; any other HTTP error
        raises a connection error.
        """
        url = self.base.with_path(path)
        try:
            async with self._session.request(
                method,
                url,
                timeout=TIMEOUT,
                ssl=None if self._verify_ssl else False,
                **kwargs,
            ) as response:
                self._note_fingerprint(response)
                if response.status in (401, 403):
                    raise PresenceArrivalAuthError("The controller refused the credential")
                response.raise_for_status()
                return await response.json(content_type=None)
        except PresenceArrivalError:
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            # Not str(err): aiohttp puts the URL, so the host, in it.
            raise PresenceArrivalConnectionError(
                f"Cannot reach the controller ({type(err).__name__})"
            ) from err
        except ValueError as err:
            raise PresenceArrivalDataError("The reply is not JSON") from err

    async def async_read_fingerprint(self) -> str | None:
        """Return the fingerprint of the certificate the host presents now.

        A bare GET of `/` carrying no credential, so a pinned certificate can
        be checked before anything secret is sent. Any HTTP status will do;
        the body is never read, and `self.fingerprint` is left as it is.
        """
        try:
            async with self._session.request(
                "GET",
                self.base.with_path("/"),
                timeout=TIMEOUT,
                ssl=None if self._verify_ssl else False,
                allow_redirects=False,
            ) as response:
                return self._read_fingerprint(response)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise PresenceArrivalConnectionError(
                f"Cannot reach the controller ({type(err).__name__})"
            ) from err

    def _note_fingerprint(self, response: aiohttp.ClientResponse) -> None:
        seen = self._read_fingerprint(response)
        if seen is None:
            return
        if self.fingerprint is not None and seen != self.fingerprint:
            self.fingerprint_changed = True
            _LOGGER.warning("The controller's certificate has changed")
        self.fingerprint = seen


def normalize_mac(value: Any) -> str:
    """Return `value` as lower-case, colon-separated hex, or raise a data error."""
    if isinstance(value, str):
        digits = value.replace("-", "").replace(":", "").lower()
        if len(digits) == 12 and all(c in "0123456789abcdef" for c in digits):
            return ":".join(digits[i : i + 2] for i in range(0, 12, 2))
    raise PresenceArrivalDataError("The reply holds a malformed MAC address")
