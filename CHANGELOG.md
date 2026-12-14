# Changelog

Every release of Presence & Arrival, newest first. Each section is the GitHub release's notes, which the Marketplace shows in the update dialog, so breaking changes and anything users must do come first. Record changes under `## Unreleased` until the release names them.

## Unreleased

- Decides who is in and whether the house is Home or Away, from the home network and phone location, with a Presence override and a dry run. Its tests replay a reconstruction of the 13 Dec probe log built from ADR 0016's figures, not the original samples.

## 0.1.0

- First release: Knows who is home and who is coming home when, from the home Wi-Fi, phone GPS and travel times.
- Needs Home Assistant 2026.12.0 or later: Residents are config subentries, and deleting one clears its repair issues.
