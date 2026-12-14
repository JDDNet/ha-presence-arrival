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
2. Enter the device's **Host**: its hostname or IP address on your network.
3. Home Assistant reads the device once to check it answers, then adds it with its entities.

Add each device the same way. The same device cannot be added twice, even at a new address.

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
