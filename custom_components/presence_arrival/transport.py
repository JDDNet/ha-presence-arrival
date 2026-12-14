"""HTTPS plumbing shared by the Omada and OPNsense clients.

Like api.py, nothing here imports Home Assistant. Every failure is one of this
package's own errors, and none of their messages (or log lines) holds a key,
MAC, hostname or IP address: only the kind of failure.
"""

import asyncio
import contextlib
import hashlib
import logging
import ssl
from collections.abc import Callable
from typing import Any

import aiohttp
from yarl import URL

from .api import PresenceArrivalConnectionError, PresenceArrivalDataError, PresenceArrivalError

_LOGGER = logging.getLogger(__name__)
TIMEOUT = aiohttp.ClientTimeout(total=10)

# Built once at import, off the event loop: loading the CA store is blocking I/O.
_VERIFIED = ssl.create_default_context()
_UNVERIFIED = ssl.create_default_context()
_UNVERIFIED.check_hostname = False
_UNVERIFIED.verify_mode = ssl.CERT_NONE

# Reads the SHA-256 fingerprint of the certificate a response came over, or None.
FingerprintReader = Callable[[aiohttp.ClientResponse], str | None]


class PresenceArrivalAuthError(PresenceArrivalError):
    """The controller refused the credential (a bad or revoked key, secret or token)."""


class PresenceArrivalCertificateError(PresenceArrivalConnectionError):
    """A pinned request met a certificate other than the saved one; nothing was sent."""


def read_fingerprint(response: aiohttp.ClientResponse) -> str | None:
    """Return the SHA-256 fingerprint of the server certificate, as lower-case hex."""
    connection = getattr(response, "connection", None)
    transport = getattr(connection, "transport", None)
    ssl_object = transport.get_extra_info("ssl_object") if transport else None
    der = ssl_object.getpeercert(binary_form=True) if ssl_object else None
    return hashlib.sha256(der).hexdigest() if der else None


class SecureTransport:
    """HTTPS only, with optional certificate checking and a recorded fingerprint.

    Unpinned (polling), a changed fingerprint is reported (`fingerprint_changed`,
    one warning) and never blocks a request: the owner decides whether to trust
    the new one. `async_check_certificate` reads it by handshake; the read from
    a response is best effort, as aiohttp often releases the connection first.
    Pinned (the setup screens), any other certificate is refused.
    """

    def __init__(
        self,
        host: str,
        session: aiohttp.ClientSession,
        *,
        port: int | None = None,
        verify_ssl: bool = True,
        known_fingerprint: str | None = None,
        pin_fingerprint: bool = False,
        fingerprint_reader: FingerprintReader = read_fingerprint,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        """Talk to `host` over HTTPS through `session`.

        With `pin_fingerprint`, every request refuses, in the TLS handshake and
        so before anything is sent, a certificate other than `known_fingerprint`.
        The setup screens use it so that a credential goes only to the
        certificate they read and save; polling does not, so a changed
        certificate is reported and never stops the source.
        """
        if pin_fingerprint and not known_fingerprint:
            raise ValueError("A pin needs a known fingerprint")
        self._ssl: bool | aiohttp.Fingerprint | None = None if verify_ssl else False
        if pin_fingerprint and known_fingerprint:
            # The exact certificate, which the handshake read already checked
            # against the CAs when Check certificate is on.
            self._ssl = aiohttp.Fingerprint(bytes.fromhex(known_fingerprint))
        self._session = session
        self._verify_ssl = verify_ssl
        self._read_fingerprint = fingerprint_reader
        # The handshake's context: the caller passes Home Assistant's (certifi's CAs);
        # without one, the system's.
        self._context = ssl_context or (_VERIFIED if verify_ssl else _UNVERIFIED)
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
                ssl=self._ssl,
                **kwargs,
            ) as response:
                self._note_fingerprint(response)
                if response.status in (401, 403):
                    raise PresenceArrivalAuthError("The controller refused the credential")
                response.raise_for_status()
                return await response.json(content_type=None)
        except PresenceArrivalError:
            raise
        except aiohttp.ServerFingerprintMismatch as err:
            raise PresenceArrivalCertificateError("The certificate has changed") from err
        except (aiohttp.ClientError, TimeoutError) as err:
            # Not str(err): aiohttp puts the URL, so the host, in it.
            raise PresenceArrivalConnectionError(
                f"Cannot reach the controller ({type(err).__name__})"
            ) from err
        except ValueError as err:
            raise PresenceArrivalDataError("The reply is not JSON") from err

    async def async_read_fingerprint(self) -> str:
        """Return the fingerprint of the certificate the host presents now.

        A bare TLS handshake and nothing more: no HTTP request, so no
        credential, is sent. With Check certificate on, an untrusted
        certificate fails here. `self.fingerprint` is left as it is.
        """
        context = self._context
        host, port = self.base.host, self.base.port
        try:
            async with asyncio.timeout(TIMEOUT.total):
                _, writer = await asyncio.open_connection(
                    host, port, ssl=context, server_hostname=host
                )
        except (OSError, TimeoutError) as err:  # ssl.SSLError is an OSError
            raise PresenceArrivalConnectionError(
                f"Cannot reach the controller ({type(err).__name__})"
            ) from err
        try:
            ssl_object = writer.get_extra_info("ssl_object")
            der = ssl_object.getpeercert(binary_form=True) if ssl_object else None
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()
        if not der:
            raise PresenceArrivalConnectionError("The controller sent no certificate")
        return hashlib.sha256(der).hexdigest()

    async def async_check_certificate(self) -> None:
        """Read the certificate by handshake and record it; flag a change, never block."""
        self._note_seen(await self.async_read_fingerprint())

    def _note_fingerprint(self, response: aiohttp.ClientResponse) -> None:
        seen = self._read_fingerprint(response)
        if seen is not None:
            self._note_seen(seen)

    def _note_seen(self, seen: str) -> None:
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
