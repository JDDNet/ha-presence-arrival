"""Config flow of the Presence & Arrival integration.

One entry only. The wizard goes Home, Network, Omada, OPNsense, Travel time,
and tests each service before going on. Residents are config subentries.
Configure (the options flow) holds the everyday settings, and Reconfigure and
Reauth change only what they name. Credentials go in `entry.data` and nowhere
else; every secret field is masked; no error, log line or repair holds a key,
MAC, hostname or location.
"""

from collections.abc import Awaitable, Mapping
from typing import Any, override

import probatio
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlowWithReload,
    SubentryFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_LATITUDE, CONF_LONGITUDE, CONF_PORT, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import repairs
from .api import PresenceArrivalDataError, PresenceArrivalError
from .const import (
    CONF_ADVANCED,
    CONF_API_KEY,
    CONF_API_SECRET,
    CONF_AWAY_AFTER_MINUTES,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_CONTROLLER_ID,
    CONF_DRY_RUN,
    CONF_FINGERPRINT,
    CONF_GOOGLE_API_KEY,
    CONF_HERE_API_KEY,
    CONF_HOME,
    CONF_OMADA,
    CONF_OPNSENSE,
    CONF_PERSON,
    CONF_PHONE_HOSTNAME,
    CONF_PHONE_MAC,
    CONF_PRESENCE_OVERRIDE,
    CONF_SITE,
    CONF_TRACKER,
    CONF_TRAVEL_TIME,
    CONF_USE_OMADA,
    CONF_USE_OPNSENSE,
    CREDENTIALS,
    DEFAULT_OPTIONS,
    DOMAIN,
    LOGGER,
    OVERRIDES,
    SUBENTRY_RESIDENT,
)
from .omada import OmadaClient, OmadaClientEntry
from .opnsense import ArpEntry, OpnsenseClient
from .transport import (
    PresenceArrivalAuthError,
    PresenceArrivalCertificateError,
    SecureTransport,
    normalize_mac,
)
from .travel_time import (
    GoogleTravelTimeClient,
    HereTravelTimeClient,
    TravelTimeApiNotEnabledError,
    TravelTimeAuthError,
    TravelTimeRateLimitedError,
)

# Fields whose values must never be shown again in a form.
SECRET_KEYS = frozenset(
    {
        CONF_API_KEY,
        CONF_API_SECRET,
        CONF_CLIENT_SECRET,
        CONF_GOOGLE_API_KEY,
        CONF_HERE_API_KEY,
        CONF_FINGERPRINT,
    }
)
OMADA_CREDENTIAL_KEYS = (CONF_API_KEY, CONF_CLIENT_ID, CONF_CLIENT_SECRET)
OMADA_ADDRESS_KEYS = (CONF_HOST, CONF_PORT, CONF_VERIFY_SSL, CONF_CONTROLLER_ID, CONF_SITE)

_SECRET = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
_TEXT = TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT))
_PORT = NumberSelector(NumberSelectorConfig(min=1, max=65535, step=1, mode=NumberSelectorMode.BOX))

# Which dict of entry.data each wizard or reauth name saves into.
SECTION_OF = {
    "home": CONF_HOME,
    "omada": CONF_OMADA,
    "opnsense": CONF_OPNSENSE,
    "travel_time": CONF_TRAVEL_TIME,
    "google": CONF_TRAVEL_TIME,
    "here": CONF_TRAVEL_TIME,
}

type Errors = dict[str, str]


def host_error(host: str) -> str | None:
    """Return the error key for an address the integration refuses, or None.

    Only HTTPS is spoken, so an `http://` address is refused by name and any
    other scheme, path or space is an invalid host. Give the host alone.
    """
    if not host:
        return "invalid_host"
    if host.lower().startswith("http://"):
        return "http_refused"
    if "://" in host or "/" in host or any(c.isspace() for c in host):
        return "invalid_host"
    return None


async def _probe[T](call: Awaitable[T]) -> tuple[T | None, str | None]:
    """Await `call`; return its result, or the error key of its failure."""
    try:
        return await call, None
    except CertificateChangedError, PresenceArrivalCertificateError:
        return None, "certificate_changed"
    except PresenceArrivalAuthError, TravelTimeAuthError:
        return None, "invalid_auth"
    except TravelTimeApiNotEnabledError:
        return None, "api_not_enabled"
    except TravelTimeRateLimitedError:
        return None, "rate_limited"
    except PresenceArrivalDataError:
        return None, "invalid_response"
    except PresenceArrivalError:
        return None, "cannot_connect"
    except Exception as err:  # the one place a bare except is allowed: the flow's last clause
        # The type only: a traceback could hold a URL with a key in it.
        LOGGER.error("Unexpected error while testing a service (%s)", type(err).__name__)
        return None, "unknown"


class CertificateChangedError(PresenceArrivalError):
    """The host presents a certificate other than the one saved; nothing was sent."""


async def _connect(hass: HomeAssistant, cfg: Mapping[str, Any]) -> SecureTransport:
    """A transport that carries a credential only over the certificate it has checked.

    A bare TLS handshake, sending nothing, reads the certificate first. If a
    fingerprint is saved for this address and the certificate differs, nothing
    goes out. Then every request is pinned to that exact certificate, so even
    one that changes between the two connections is refused in the handshake,
    before the credential is sent. A certificate that cannot be read is no match.
    """
    seen = await _transport(hass, cfg).async_read_fingerprint()
    known = cfg.get(CONF_FINGERPRINT)
    if known and seen != known:
        raise CertificateChangedError("The certificate has changed")
    return _transport(hass, cfg, pin=seen)


def _transport(
    hass: HomeAssistant, cfg: Mapping[str, Any], *, pin: str | None = None
) -> SecureTransport:
    verify = cfg.get(CONF_VERIFY_SSL, True)
    return SecureTransport(
        cfg[CONF_HOST],
        async_get_clientsession(hass, verify_ssl=verify),
        port=cfg.get(CONF_PORT),
        verify_ssl=verify,
        known_fingerprint=pin or cfg.get(CONF_FINGERPRINT),
        pin_fingerprint=pin is not None,
    )


async def _read_omada(
    hass: HomeAssistant, cfg: Mapping[str, Any]
) -> tuple[list[OmadaClientEntry], str | None]:
    """Read Omada's client list; also return the certificate's fingerprint."""
    transport = await _connect(hass, cfg)
    client = OmadaClient(
        transport,
        cfg[CONF_CONTROLLER_ID],
        cfg[CONF_SITE],
        client_id=cfg.get(CONF_CLIENT_ID),
        client_secret=cfg.get(CONF_CLIENT_SECRET),
        api_key=cfg.get(CONF_API_KEY),
    )
    return await client.async_get_clients(), transport.fingerprint


async def _read_opnsense(
    hass: HomeAssistant, cfg: Mapping[str, Any]
) -> tuple[list[ArpEntry], str | None]:
    """Read OPNsense's ARP table; also return the certificate's fingerprint."""
    transport = await _connect(hass, cfg)
    client = OpnsenseClient(transport, cfg[CONF_API_KEY], cfg[CONF_API_SECRET])
    return await client.async_get_arp(), transport.fingerprint


# --- Schemas -----------------------------------------------------------------


def _home_schema(hass: HomeAssistant) -> probatio.Schema:
    return probatio.Schema(
        {
            probatio.Required(CONF_LATITUDE, default=hass.config.latitude): NumberSelector(
                NumberSelectorConfig(min=-90, max=90, step="any", mode=NumberSelectorMode.BOX)
            ),
            probatio.Required(CONF_LONGITUDE, default=hass.config.longitude): NumberSelector(
                NumberSelectorConfig(min=-180, max=180, step="any", mode=NumberSelectorMode.BOX)
            ),
        }
    )


NETWORK_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_USE_OMADA, default=True): BooleanSelector(),
        probatio.Required(CONF_USE_OPNSENSE, default=False): BooleanSelector(),
    }
)

_OMADA_CREDENTIAL_FIELDS = {
    probatio.Optional(CONF_API_KEY): _SECRET,
    probatio.Optional(CONF_CLIENT_ID): _TEXT,
    probatio.Optional(CONF_CLIENT_SECRET): _SECRET,
}
OMADA_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): _TEXT,
        probatio.Optional(CONF_PORT): _PORT,
        probatio.Required(CONF_VERIFY_SSL, default=True): BooleanSelector(),
        probatio.Required(CONF_CONTROLLER_ID): _TEXT,
        probatio.Required(CONF_SITE): _TEXT,
        **_OMADA_CREDENTIAL_FIELDS,
    }
)
OMADA_REAUTH_SCHEMA = probatio.Schema(_OMADA_CREDENTIAL_FIELDS)

_OPNSENSE_CREDENTIAL_FIELDS = {
    probatio.Optional(CONF_API_KEY): _SECRET,
    probatio.Optional(CONF_API_SECRET): _SECRET,
}
OPNSENSE_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): _TEXT,
        probatio.Optional(CONF_PORT): _PORT,
        probatio.Required(CONF_VERIFY_SSL, default=True): BooleanSelector(),
        **_OPNSENSE_CREDENTIAL_FIELDS,
    }
)
OPNSENSE_REAUTH_SCHEMA = probatio.Schema(_OPNSENSE_CREDENTIAL_FIELDS)

TRAVEL_TIME_SCHEMA = probatio.Schema(
    {
        probatio.Optional(CONF_GOOGLE_API_KEY): _SECRET,
        probatio.Optional(CONF_HERE_API_KEY): _SECRET,
    }
)
GOOGLE_SCHEMA = probatio.Schema({probatio.Optional(CONF_GOOGLE_API_KEY): _SECRET})
HERE_SCHEMA = probatio.Schema({probatio.Optional(CONF_HERE_API_KEY): _SECRET})


# --- Validators: (cfg, errors). A cfg of None means the form is shown again. --


async def _validate_home(
    hass: HomeAssistant, user_input: dict[str, Any], existing: Mapping[str, Any], mode: str
) -> tuple[dict[str, Any] | None, Errors]:
    return {
        CONF_LATITUDE: float(user_input[CONF_LATITUDE]),
        CONF_LONGITUDE: float(user_input[CONF_LONGITUDE]),
    }, {}


def _address(user_input: Mapping[str, Any], errors: Errors) -> dict[str, Any]:
    """The host, port and certificate checking typed into a form."""
    host = str(user_input[CONF_HOST]).strip()
    if error := host_error(host):
        errors[CONF_HOST] = error
    address: dict[str, Any] = {
        CONF_HOST: host,
        CONF_VERIFY_SSL: bool(user_input.get(CONF_VERIFY_SSL, True)),
    }
    if user_input.get(CONF_PORT):
        address[CONF_PORT] = int(user_input[CONF_PORT])
    return address


def _pin(base: dict[str, Any], existing: Mapping[str, Any], mode: str) -> None:
    """Carry the saved fingerprint into the probe when the address is unchanged."""
    known = existing.get(CONF_FINGERPRINT)
    if not known:
        return
    same = mode == "reauth" or (
        mode == "reconfigure"
        and base.get(CONF_HOST) == existing.get(CONF_HOST)
        and (base.get(CONF_PORT) or 443) == (existing.get(CONF_PORT) or 443)
    )
    if same:
        base[CONF_FINGERPRINT] = known


def _fingerprint_result(
    cfg: dict[str, Any], seen: str | None
) -> tuple[dict[str, Any] | None, Errors]:
    """Save the seen fingerprint, unless it differs from the one the probe was pinned to."""
    known = cfg.get(CONF_FINGERPRINT)
    if known and seen != known:  # an unread certificate is no match either
        return None, {"base": "certificate_changed"}
    if seen:
        cfg[CONF_FINGERPRINT] = seen
    return cfg, {}


def _credentials(
    keys: tuple[str, ...], user_input: Mapping[str, Any], existing: Mapping[str, Any], mode: str
) -> dict[str, Any]:
    """The credential fields typed into a form. Reconfigure keeps the saved ones when all are blank."""
    typed = {k: str(user_input[k]).strip() for k in keys if str(user_input.get(k) or "").strip()}
    if not typed and mode == "reconfigure":
        return {k: existing[k] for k in keys if k in existing}
    return typed


async def _validate_omada(
    hass: HomeAssistant, user_input: dict[str, Any], existing: Mapping[str, Any], mode: str
) -> tuple[dict[str, Any] | None, Errors]:
    errors: Errors = {}
    if mode == "reauth":
        base = {k: existing[k] for k in OMADA_ADDRESS_KEYS if k in existing}
    else:
        base = _address(user_input, errors)
        base[CONF_CONTROLLER_ID] = str(user_input[CONF_CONTROLLER_ID]).strip()
        base[CONF_SITE] = str(user_input[CONF_SITE]).strip()
    _pin(base, existing, mode)
    creds = _credentials(OMADA_CREDENTIAL_KEYS, user_input, existing, mode)
    if CONF_API_KEY in creds and (CONF_CLIENT_ID in creds or CONF_CLIENT_SECRET in creds):
        errors["base"] = "credentials_both"
    elif CONF_API_KEY not in creds and not (
        CONF_CLIENT_ID in creds and CONF_CLIENT_SECRET in creds
    ):
        errors["base"] = "credentials_missing"
    if errors:
        return None, errors
    cfg = base | creds
    result, error = await _probe(_read_omada(hass, cfg))
    if error or result is None:
        return None, {"base": error or "unknown"}
    return _fingerprint_result(cfg, result[1])


async def _validate_opnsense(
    hass: HomeAssistant, user_input: dict[str, Any], existing: Mapping[str, Any], mode: str
) -> tuple[dict[str, Any] | None, Errors]:
    errors: Errors = {}
    if mode == "reauth":
        base = {k: existing[k] for k in (CONF_HOST, CONF_PORT, CONF_VERIFY_SSL) if k in existing}
    else:
        base = _address(user_input, errors)
    _pin(base, existing, mode)
    creds = _credentials((CONF_API_KEY, CONF_API_SECRET), user_input, existing, mode)
    if len(creds) < 2:
        errors["base"] = "credentials_missing"
    if errors:
        return None, errors
    cfg = base | creds
    result, error = await _probe(_read_opnsense(hass, cfg))
    if error or result is None:
        return None, {"base": error or "unknown"}
    return _fingerprint_result(cfg, result[1])


async def _validate_keys(
    hass: HomeAssistant,
    user_input: dict[str, Any],
    existing: Mapping[str, Any],
    mode: str,
    wanted: tuple[str, ...],
) -> tuple[dict[str, Any] | None, Errors]:
    """Check each typed key (Google or HERE) with a tiny route; keep the rest as saved."""
    session = async_get_clientsession(hass)
    clients = {
        CONF_GOOGLE_API_KEY: GoogleTravelTimeClient,
        CONF_HERE_API_KEY: HereTravelTimeClient,
    }
    typed = _credentials(wanted, user_input, {}, "setup")
    errors: Errors = {}
    for key, value in typed.items():
        _, error = await _probe(clients[key](session, value).async_check_key())
        if error:
            errors[key] = error
    if mode == "reauth" and not typed:
        errors["base"] = "credentials_missing"
    if errors:
        return None, errors
    return dict(existing) | typed, {}


async def _validate_travel_time(
    hass: HomeAssistant, user_input: dict[str, Any], existing: Mapping[str, Any], mode: str
) -> tuple[dict[str, Any] | None, Errors]:
    return await _validate_keys(
        hass, user_input, existing, mode, (CONF_GOOGLE_API_KEY, CONF_HERE_API_KEY)
    )


async def _validate_google(
    hass: HomeAssistant, user_input: dict[str, Any], existing: Mapping[str, Any], mode: str
) -> tuple[dict[str, Any] | None, Errors]:
    return await _validate_keys(hass, user_input, existing, mode, (CONF_GOOGLE_API_KEY,))


async def _validate_here(
    hass: HomeAssistant, user_input: dict[str, Any], existing: Mapping[str, Any], mode: str
) -> tuple[dict[str, Any] | None, Errors]:
    return await _validate_keys(hass, user_input, existing, mode, (CONF_HERE_API_KEY,))


VALIDATORS = {
    "home": _validate_home,
    "omada": _validate_omada,
    "opnsense": _validate_opnsense,
    "travel_time": _validate_travel_time,
    "google": _validate_google,
    "here": _validate_here,
}


def _schema_for(hass: HomeAssistant, name: str, mode: str) -> probatio.Schema:
    reauth = mode == "reauth"
    return {
        "home": lambda: _home_schema(hass),
        "omada": lambda: OMADA_REAUTH_SCHEMA if reauth else OMADA_SCHEMA,
        "opnsense": lambda: OPNSENSE_REAUTH_SCHEMA if reauth else OPNSENSE_SCHEMA,
        "travel_time": lambda: TRAVEL_TIME_SCHEMA,
        "google": lambda: GOOGLE_SCHEMA,
        "here": lambda: HERE_SCHEMA,
    }[name]()


class PresenceArrivalConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the one entry; Reconfigure and Reauth change what they name."""

    VERSION = 1

    def __init__(self) -> None:
        """Start with nothing collected."""
        self._data: dict[str, Any] = {}
        self._use: dict[str, bool] = {}

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowWithReload:
        """Configure: the everyday settings."""
        return PresenceArrivalOptionsFlow()

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """A Resident is a subentry."""
        return {SUBENTRY_RESIDENT: ResidentSubentryFlow}

    @property
    def _mode(self) -> str:
        if self.source == SOURCE_RECONFIGURE:
            return "reconfigure"
        if self.source == SOURCE_REAUTH:
            return "reauth"
        return "setup"

    # -- The screen every service shares ---------------------------------------

    async def _async_service(
        self, name: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Show a service's form; test what is typed; save it or show the errors."""
        mode = self._mode
        step_id = f"{mode}_{name}" if mode != "setup" else "user" if name == "home" else name
        existing: Mapping[str, Any] = {}
        if mode != "setup":
            entry = (
                self._get_reconfigure_entry() if mode == "reconfigure" else self._get_reauth_entry()
            )
            existing = entry.data.get(SECTION_OF[name], {})
        errors: Errors = {}
        if user_input is not None:
            cfg, errors = await VALIDATORS[name](self.hass, user_input, existing, mode)
            if cfg is not None:
                return await self._async_saved(name, cfg)
            if errors.get("base") == "certificate_changed":
                await self._async_report_certificate(name, existing)
        # Never put a secret back into a form.
        shown = {k: v for k, v in existing.items() if k not in SECRET_KEYS}
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                _schema_for(self.hass, name, mode), user_input or shown
            ),
            errors=errors,
        )

    async def _async_report_certificate(self, name: str, existing: Mapping[str, Any]) -> None:
        """Raise the certificate_changed repair, so the new certificate can be trusted there.

        The pinned probe stopped before sending anything; this reads the new
        fingerprint again, without a credential, for the repair to offer.
        """
        known = existing.get(CONF_FINGERPRINT)
        try:
            seen = await _transport(self.hass, existing).async_read_fingerprint()
        except PresenceArrivalError:
            return
        if seen and seen != known:
            entry = (
                self._get_reconfigure_entry()
                if self._mode == "reconfigure"
                else self._get_reauth_entry()
            )
            repairs.async_report_certificate_changed(self.hass, entry, name, seen)

    async def _async_saved(self, name: str, cfg: dict[str, Any]) -> ConfigFlowResult:
        """The service passed its test: move on, or save into the entry."""
        if self._mode != "setup":
            entry = (
                self._get_reconfigure_entry()
                if self._mode == "reconfigure"
                else self._get_reauth_entry()
            )
            return self.async_update_reload_and_abort(entry, data_updates={SECTION_OF[name]: cfg})
        self._data[SECTION_OF[name]] = cfg
        if name == "home":
            return await self.async_step_network()
        if name == "omada" and self._use.get("opnsense"):
            return await self.async_step_opnsense()
        if name in ("home", "omada", "opnsense"):
            return await self.async_step_travel_time()
        return self.async_create_entry(
            title="Presence & Arrival", data=self._data, options=dict(DEFAULT_OPTIONS)
        )

    # -- Setup -----------------------------------------------------------------

    @override
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Home: where the house is."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        return await self._async_service("home", user_input)

    async def async_step_network(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Network: which of Omada and OPNsense to read."""
        errors: Errors = {}
        if user_input is not None:
            self._use = {
                "omada": bool(user_input[CONF_USE_OMADA]),
                "opnsense": bool(user_input[CONF_USE_OPNSENSE]),
            }
            if not any(self._use.values()):
                errors["base"] = "no_network_source"
            elif self._use["omada"]:
                return await self.async_step_omada()
            else:
                return await self.async_step_opnsense()
        return self.async_show_form(step_id="network", data_schema=NETWORK_SCHEMA, errors=errors)

    async def async_step_omada(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Omada: the controller, tested by reading its client list."""
        return await self._async_service("omada", user_input)

    async def async_step_opnsense(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """OPNsense: the firewall, tested by reading its ARP table."""
        return await self._async_service("opnsense", user_input)

    async def async_step_travel_time(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Travel time: Google and HERE keys, each tested with one tiny route."""
        return await self._async_service("travel_time", user_input)

    # -- Reconfigure: a menu ---------------------------------------------------

    @override
    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose what to change."""
        return self.async_show_menu(
            step_id="reconfigure",
            menu_options=[
                "reconfigure_home",
                "reconfigure_omada",
                "reconfigure_opnsense",
                "reconfigure_travel_time",
            ],
        )

    async def async_step_reconfigure_home(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change where the house is."""
        return await self._async_service("home", user_input)

    async def async_step_reconfigure_omada(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the Omada controller."""
        return await self._async_service("omada", user_input)

    async def async_step_reconfigure_opnsense(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the OPNsense firewall."""
        return await self._async_service("opnsense", user_input)

    async def async_step_reconfigure_travel_time(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the travel-time keys."""
        return await self._async_service("travel_time", user_input)

    # -- Reauth: only the credential that failed -------------------------------

    @override
    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Ask again for the credential named in the context, and no other."""
        credential = self.context.get("credential")
        if credential not in CREDENTIALS:
            return self.async_abort(reason="unknown_credential")
        return await self._async_service(credential, None)

    async def async_step_reauth_omada(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Omada refused the credential."""
        return await self._async_service("omada", user_input)

    async def async_step_reauth_opnsense(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """OPNsense refused the key."""
        return await self._async_service("opnsense", user_input)

    async def async_step_reauth_google(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Google refused the key."""
        return await self._async_service("google", user_input)

    async def async_step_reauth_here(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """HERE refused the key."""
        return await self._async_service("here", user_input)


class PresenceArrivalOptionsFlow(OptionsFlowWithReload):
    """Configure: the everyday settings, and a collapsed Advanced section."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        """Show the settings; save them flat."""
        current = DEFAULT_OPTIONS | dict(self.config_entry.options)
        if user_input is not None:
            advanced = user_input.pop(CONF_ADVANCED, {})
            return self.async_create_entry(
                data={
                    CONF_DRY_RUN: user_input[CONF_DRY_RUN],
                    CONF_PRESENCE_OVERRIDE: user_input[CONF_PRESENCE_OVERRIDE],
                    CONF_AWAY_AFTER_MINUTES: int(
                        advanced.get(CONF_AWAY_AFTER_MINUTES, current[CONF_AWAY_AFTER_MINUTES])
                    ),
                }
            )
        schema = probatio.Schema(
            {
                probatio.Required(CONF_DRY_RUN, default=current[CONF_DRY_RUN]): BooleanSelector(),
                probatio.Required(
                    CONF_PRESENCE_OVERRIDE, default=current[CONF_PRESENCE_OVERRIDE]
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=list(OVERRIDES),
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key=CONF_PRESENCE_OVERRIDE,
                    )
                ),
                probatio.Required(CONF_ADVANCED): section(
                    probatio.Schema(
                        {
                            probatio.Required(
                                CONF_AWAY_AFTER_MINUTES, default=current[CONF_AWAY_AFTER_MINUTES]
                            ): NumberSelector(
                                NumberSelectorConfig(
                                    min=1,
                                    max=120,
                                    step=1,
                                    mode=NumberSelectorMode.BOX,
                                    unit_of_measurement="min",
                                )
                            )
                        }
                    ),
                    {"collapsed": True},
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)


def _client_label(client: OmadaClientEntry) -> str:
    """The hostname Omada knows a phone by, then its MAC and whether it is online."""
    details = f"{client.mac}, online" if client.active else client.mac
    return f"{client.hostname} ({details})" if client.hostname else details


class ResidentSubentryFlow(ConfigSubentryFlow):
    """Add Resident, and edit one: a person, their Companion GPS tracker and phone."""

    def __init__(self) -> None:
        super().__init__()
        self._hostnames: dict[str, str] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Add a Resident."""
        return await self._async_resident("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Edit a Resident."""
        return await self._async_resident("reconfigure", user_input)

    async def _async_resident(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        options = await self._async_phone_options(entry)
        subentry = self._get_reconfigure_subentry() if step_id == "reconfigure" else None
        errors: Errors = {}
        if user_input is not None:
            data: dict[str, Any] = {
                CONF_PERSON: user_input[CONF_PERSON],
                CONF_TRACKER: user_input[CONF_TRACKER],
            }
            if mac := str(user_input.get(CONF_PHONE_MAC) or "").strip():
                try:
                    data[CONF_PHONE_MAC] = normalize_mac(mac)
                except PresenceArrivalDataError:
                    errors[CONF_PHONE_MAC] = "invalid_mac"
            hostname = str(user_input.get(CONF_PHONE_HOSTNAME) or "").strip().lower()
            before = subentry.data if subentry else {}
            if (
                CONF_PHONE_MAC in data
                and data[CONF_PHONE_MAC] != before.get(CONF_PHONE_MAC)
                and hostname == before.get(CONF_PHONE_HOSTNAME, "")
            ):
                # Another phone, and the hostname field left as it was: take the
                # name Omada knows the new phone by, or none.
                hostname = self._hostnames.get(data[CONF_PHONE_MAC], "")
            if hostname:
                data[CONF_PHONE_HOSTNAME] = hostname
            taken = {
                s.unique_id
                for s in entry.subentries.values()
                if subentry is None or s.subentry_id != subentry.subentry_id
            }
            if data[CONF_PERSON] in taken:
                errors[CONF_PERSON] = "already_resident"
            if not errors:
                state = self.hass.states.get(data[CONF_PERSON])
                title = state.name if state else data[CONF_PERSON]
                if subentry is not None:
                    return self.async_update_reload_and_abort(
                        entry, subentry, title=title, data=data, unique_id=data[CONF_PERSON]
                    )
                return self.async_create_entry(title=title, data=data, unique_id=data[CONF_PERSON])
        suggested = user_input or (dict(subentry.data) if subentry else {})
        schema = probatio.Schema(
            {
                probatio.Required(CONF_PERSON): EntitySelector(
                    EntitySelectorConfig(domain="person")
                ),
                probatio.Required(CONF_TRACKER): EntitySelector(
                    EntitySelectorConfig(domain="device_tracker", integration="mobile_app")
                ),
                probatio.Optional(CONF_PHONE_MAC): SelectSelector(
                    SelectSelectorConfig(
                        options=options,
                        custom_value=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                probatio.Optional(CONF_PHONE_HOSTNAME): _TEXT,
            }
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    async def _async_phone_options(self, entry: ConfigEntry) -> list[SelectOptionDict]:
        """Omada's clients (online first), or none when Omada is unset or does not answer."""
        if CONF_OMADA not in entry.data:
            return []
        result, _ = await _probe(_read_omada(self.hass, entry.data[CONF_OMADA]))
        if result is None:
            return []
        clients = sorted(result[0], key=lambda c: (not c.active, c.mac))
        self._hostnames = {c.mac: c.hostname for c in clients if c.hostname}
        return [SelectOptionDict(value=c.mac, label=_client_label(c)) for c in clients]
