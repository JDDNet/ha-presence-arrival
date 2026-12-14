# Presence & Arrival

Knows who is home and who is coming home when, from the home Wi-Fi, phone GPS and travel times.

<!-- ha-marketplace:exclude-start -->
[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=JDDNet&repository=ha-presence-arrival&category=integration)

Until this repository is in the Marketplace catalog, installing it from the link asks you to connect Home Assistant to GitHub.

To install by hand, copy the [`custom_components/presence_arrival`](custom_components/presence_arrival) folder into the `custom_components/` folder of your Home Assistant configuration, then restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Setup

[![Open your Home Assistant instance and start setting up Presence & Arrival.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=presence_arrival)

1. Go to **Settings › Devices & services**, select **Add integration**, and pick **Presence & Arrival**.
2. **Home**: confirm where the house is.
3. **Network**: choose Omada, OPNsense or both. Omada is read first; OPNsense's ARP table is the fallback.
4. **Omada** and **OPNsense**: enter the host alone (only HTTPS is used; an `http://` address is refused), then the credential. Each is tested before the wizard goes on. Give each a read-only credential: an Omada Open API application or key limited to the one site, and an OPNsense user with only the Diagnostics: ARP Table privilege.
5. **Travel time**: optionally enter a Google and a HERE API key, each restricted to its one API and tested with one tiny route. Waze needs no key.

There is one entry for the whole house. Credentials are kept in the entry only, and every secret field is masked.

### Residents

On the entry, select **Add Resident**: pick the person, their Companion app's GPS tracker and, optionally, their phone from Omada's client list or by typing its MAC address (and hostname). Edit or delete a Resident from the same list.

### Changing settings later

- **Configure** holds the everyday settings (dry run, the Presence override) and a collapsed **Advanced** section.
- **Reconfigure** is a menu: Home, Omada, OPNsense or Travel time. Leave a credential field empty to keep the saved one.
- **Reauth** asks again only for the credential that failed (Omada, OPNsense, Google or HERE).
- **Repairs** report a changed certificate (trust the new one or not), a rejected credential, and a Resident whose hostname matches more than one client. Their text never holds a key, MAC, hostname or location.

## Entities

One device per Resident (named after them) and one **House** device. Entity ids come from the device name; `<name>` is the Resident's.

| Entity | What it shows |
|---|---|
| `binary_sensor.<name>_in` | In or out: on the network and location combined |
| `binary_sensor.<name>_on_network` | On the network (Omada, ARP fallback); unavailable when both fail |
| `sensor.<name>_whereabouts` | Home, On the network, Out, Heading home, Location unknown or Location out of date |
| `sensor.<name>_estimated_arrival` | On a Journey, else unknown; its `service` attribute says which answered (Google, HERE, Waze, rough) |
| `sensor.<name>_certainty` | On a Journey, else unknown |
| `sensor.<name>_travel_mode` | Walking, Cycling or Driving, on a Journey |
| `sensor.<name>_distance` | km from the Companion tracker's GPS to the house; no Proximity needed |
| `binary_sensor.house_occupied` | Home or Away, after the minutes before Away and the Presence override |
| `sensor.house_presence_reason` | Phones or Presence override |
| `select.house_presence_override` | Auto, Home or Away |
| `button.house_reset_learning` | Forget the Journeys and learned corrections |
| `sensor.house_journeys_recorded` | The count; `learning_in_use` says whether the learning is in use yet |
| `switch.house_dry_run` | On at first setup: everything is worked out and shown, but nothing should act on it yet |
| `binary_sensor.house_omada_connected`, `binary_sensor.house_opnsense_connected`, `sensor.house_google_requests_today`, `…_here_…`, `…_waze_…` | Diagnostic: source health and requests per service today |

Each Resident is followed by their Companion app's GPS tracker, never by their `person`.

### Events

Both are in the logbook and never hold a coordinate, MAC or hostname.

- `presence_arrival_arrival`: `resident`, `at`. A Resident became in while the house was Away.
- `presence_arrival_journey_ended`: `resident`, `outcome` (`arrived`, `dropped` or `cut`), `started`, `ended`, `travel_mode`, `error_minutes` (actual minus Estimated arrival; `arrived` only, else null).

### Restarts and reloads

A Journey in progress, its timers and the learning are kept in the integration's storage, so a restart, or a reload (adding or removing a Resident) loses nothing. The dry run and the Presence override are kept in the entry's options.

### Diagnostics

Keys, controller addresses and IDs, MACs, hostnames, IPs, every coordinate, and the Residents' names and entity ids are redacted ("Resident 1", "Resident 2"). A certificate that changes is flagged as a repair; polling carries on.

## Removal

1. Go to **Settings › Devices & services**, open **Presence & Arrival**, and on each entry select **⋮ › Delete**. Its devices and entities go with it.
2. To remove the integration's files, open **Presence & Arrival** in the Marketplace and select **⋮ › Uninstall**: it refuses while an entry is still set up, and offers **Delete and uninstall**. Installed by hand: delete `custom_components/presence_arrival/`, then restart Home Assistant.

## Compatibility

Home Assistant 2026.12.0 or later (Residents are config subentries, and deleting one clears its repair issues).
