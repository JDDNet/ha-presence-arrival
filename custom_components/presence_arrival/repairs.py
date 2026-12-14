"""Repairs: a changed certificate, a hostname matching more than one client, a rejected credential.

The plain text of an issue names only the service ("Omada", "Google"): never a
key, MAC, hostname or location. What a fix needs (the new fingerprint, which
credential) travels in the issue's `data`, which the user never reads.
"""

from typing import Any, override

from homeassistant.components.repairs import ConfirmRepairFlow, RepairsFlow
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .const import CONF_FINGERPRINT, DOMAIN

SERVICE_NAMES = {
    "omada": "Omada",
    "opnsense": "OPNsense",
    "google": "Google",
    "here": "HERE",
}
CERTIFICATE_CHANGED = "certificate_changed"
CREDENTIAL_REJECTED = "credential_rejected"
HOSTNAME_AMBIGUOUS = "hostname_ambiguous"


@callback
def async_report_certificate_changed(
    hass: HomeAssistant, entry: ConfigEntry, service: str, fingerprint: str
) -> None:
    """The controller's certificate is not the one trusted: ask whether to trust the new one."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{CERTIFICATE_CHANGED}_{service}",
        config_entry_id=entry.entry_id,
        data={"entry_id": entry.entry_id, "service": service, CONF_FINGERPRINT: fingerprint},
        is_fixable=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key=CERTIFICATE_CHANGED,
        translation_placeholders={"service": SERVICE_NAMES[service]},
    )


@callback
def async_report_rejected_credential(
    hass: HomeAssistant, entry: ConfigEntry, credential: str
) -> None:
    """A service refused its credential: fixing it starts Reauth for that credential only."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{CREDENTIAL_REJECTED}_{credential}",
        config_entry_id=entry.entry_id,
        data={"entry_id": entry.entry_id, "credential": credential},
        is_fixable=True,
        severity=ir.IssueSeverity.ERROR,
        translation_key=CREDENTIAL_REJECTED,
        translation_placeholders={"service": SERVICE_NAMES[credential]},
    )


@callback
def async_report_ambiguous_hostname(
    hass: HomeAssistant, entry: ConfigEntry, subentry_id: str
) -> None:
    """A Resident's hostname matches more than one client: pick the phone's MAC instead.

    Not fixable here: the Resident's own reconfigure screen is where the MAC is
    chosen. The issue goes with the Resident, or when `async_clear` runs.
    """
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{HOSTNAME_AMBIGUOUS}_{subentry_id}",
        config_entry_id=entry.entry_id,
        config_subentry_id=subentry_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=HOSTNAME_AMBIGUOUS,
    )


@callback
def async_clear(hass: HomeAssistant, kind: str, name: str) -> None:
    """Remove the issue of `kind` for a service, credential or Resident named `name`."""
    ir.async_delete_issue(hass, DOMAIN, f"{kind}_{name}")


class TrustCertificateFlow(ConfirmRepairFlow):
    """Trust the controller's new certificate: record its fingerprint, then reload."""

    def __init__(self, data: dict[str, Any]) -> None:
        """Remember which entry and service the issue is about."""
        self._data = data

    @override
    async def async_step_confirm(self, user_input: dict[str, str] | None = None):
        """On confirmation, trust the new fingerprint."""
        if user_input is not None:
            entry = self.hass.config_entries.async_get_known_entry(self._data["entry_id"])
            service = self._data["service"]
            self.hass.config_entries.async_update_entry(
                entry,
                data=entry.data
                | {service: entry.data[service] | {CONF_FINGERPRINT: self._data[CONF_FINGERPRINT]}},
            )
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
            return self.async_create_entry(data={})
        return await super().async_step_confirm(user_input)


class ReauthFlow(ConfirmRepairFlow):
    """Start Reauth for the one credential that was rejected."""

    def __init__(self, data: dict[str, Any]) -> None:
        """Remember which entry and credential the issue is about."""
        self._data = data

    @override
    async def async_step_confirm(self, user_input: dict[str, str] | None = None):
        """On confirmation, open the Reauth screen for that credential."""
        if user_input is not None:
            entry = self.hass.config_entries.async_get_known_entry(self._data["entry_id"])
            entry.async_start_reauth(self.hass, context={"credential": self._data["credential"]})
            return self.async_create_entry(data={})
        return await super().async_step_confirm(user_input)


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, str | int | float | None] | None
) -> RepairsFlow:
    """Build the fix flow of a fixable issue."""
    assert data is not None
    if issue_id.startswith(CERTIFICATE_CHANGED):
        return TrustCertificateFlow(data)
    return ReauthFlow(data)
