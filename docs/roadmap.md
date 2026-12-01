# Roadmap and remaining validation

Implemented features are described in the [implementation map](implementation-inventory.md). This page records areas that still require environment-specific evidence or a separate product decision; it does not reopen historical work merely because an old checklist was unchecked.

## Validation areas

| Area | What to establish | Existing starting point |
| --- | --- | --- |
| Native desktop experience | Clean-user launch, tray, file-manager visibility, upgrade/data retention, and keyboard/accessibility behavior on each intended desktop | [Platform matrix](reference/compatibility-matrix.md), [UI QA](ui-visual-qa.md) |
| Linux distributions | Target-distribution package/runtime and Nautilus/Dolphin/Nemo behavior beyond the Ubuntu CI environment | [Linux guide](getting-started/linux.md) |
| macOS hardware | Native Intel/Apple Silicon interaction, power events, and accessibility; hosted package success is already recorded for v9.6.0 | [Version-specific evidence](acceptance-traceability.md) |
| Mutagen and SSH combinations | Version, endpoint, host-key, reconnect, forwarding/socket, and latency scenarios actually intended for support | [Runtime tests](TESTING.md), [remote inspection](security/remote-inspection.md) |
| Diagnostics | Independent review of exported data and Session Doctor findings against sanitized real incidents | [Privacy](privacy.md), [Doctor](session-doctor.md) |
| Performance and long runs | Reference-machine measurements, visible-window responsiveness, tray idle usage, and soak results tied to a candidate | [Performance](developer/performance.md) |

These are validation scopes, not evidence that the corresponding implementation is missing. Record the commit, environment, scenario, and outcome when adding a receipt. Do not replace a missing native/manual observation with an old synthetic benchmark or hosted build result.

## Current product boundaries

Manual conflict writes remain limited to supported local/local Windows cases. Remote inspection stays read-only. Conflict recommendations are advisory; automatic mutation is not enabled by a recommendation. Linux daemon registration is managed outside MutaUI; no Finder/Services integration is shipped. See [capabilities](capability-matrix.md) before planning new support.

Distribution is unsigned; signing and notarization are not current release prerequisites. Release checks and package formats are defined by the current workflow and [release guide](developer/build-and-release.md). Creating documentation or a PR does not request a new release.

## Historical plans

The [historical archive](history.md) retains prior reports/specifications. The earlier [PR-001–041 roadmap](https://github.com/Harfusha/MutaUI/blob/1dd72baff4d80a7a7205d5be80b6ed96cc7bbfc8/docs/roadmap.md) remains available in Git history. Repository-owned Hub plans retain their task history; their recorded runs, pending signing steps, and old acceptance claims must be reconciled with current source and the user's current scope before being used.
