# Changelog

Every release of Presence & Arrival, newest first. Each section is the GitHub release's notes, which the Marketplace shows in the update dialog, so breaking changes and anything users must do come first. Record changes under `## Unreleased` until the release names them.

## Unreleased

- Adds the setup wizard (Home, Network, Omada, OPNsense, Travel time, each tested; `http://` refused), Add Resident, Configure, Reconfigure, Reauth and repairs for a changed certificate, a rejected credential and an ambiguous hostname. One entry only. The setup screens read each controller's certificate with a bare TLS handshake and pin the requests that carry a credential to it, so a credential never goes over another certificate; in Reauth and a Reconfigure that keeps the address, a certificate other than the saved one is refused, nothing is saved, and the changed-certificate repair offers to trust it. A phone picked from Omada's client list keeps its hostname as well as its MAC, and editing a Resident to another phone takes that phone's hostname.
- Decides who is in and whether the house is Home or Away, from the home network and phone location, with a Presence override and a dry run. Its tests replay a reconstruction of the 13 Dec probe log built from ADR 0016's figures, not the original samples.
- Works out Journeys: when a Resident is heading home, their Travel mode, Estimated arrival (Google, HERE, then Waze, then a rough estimate), Certainty and what past Journeys teach. Every Resident on a Journey is asked about, each on a gap of a fifth of the time to their Estimated arrival (2 to 30 minutes).

- Wires it all into Home Assistant: a coordinator per source (Omada, OPNsense) and an engine that follows each Resident's Companion GPS tracker; one device per Resident and a House device with their entities, `switch.house_dry_run` (on at first setup), the `presence_arrival_arrival` and `presence_arrival_journey_ended` events, Journeys, timers and learning kept in storage across restarts and reloads, and diagnostics that redact keys, addresses, IDs, MACs, hostnames, IPs, coordinates and Residents' names. Adding, editing or removing a Resident reloads the entry. Polling checks each certificate with a bare TLS handshake, using Home Assistant's own CA store, and raises the changed-certificate repair without ever stopping the source.

- Adds travel-time clients for Google Routes, HERE Routing and Waze (driving only), each returning seconds to arrive or a typed error, with a key check for Google and HERE. Requires `python-google-maps-routing-api>=0.0.4`, `here-routing>=1.2.0` and `pywaze>=1.2.4`: at least the versions Home Assistant's own travel-time integrations use, and free to follow them when Home Assistant updates them.

## 0.1.0

- First release: Knows who is home and who is coming home when, from the home Wi-Fi, phone GPS and travel times.
- Needs Home Assistant 2026.12.0 or later: Residents are config subentries, and deleting one clears its repair issues.
