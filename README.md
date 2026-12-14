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

| Entity | What it shows |
|---|---|
| **Value** (sensor) | The value the device reports, read every 30 seconds |

When the device stops answering, its entities show as unavailable until it answers again.

## Removal

1. Go to **Settings › Devices & services**, open **Presence & Arrival**, and on each entry select **⋮ › Delete**. Its devices and entities go with it.
2. To remove the integration's files, open **Presence & Arrival** in the Marketplace and select **⋮ › Uninstall**: it refuses while an entry is still set up, and offers **Delete and uninstall**. Installed by hand: delete `custom_components/presence_arrival/`, then restart Home Assistant.

## Compatibility

Home Assistant 2026.12.0 or later (Residents are config subentries, and deleting one clears its repair issues).
