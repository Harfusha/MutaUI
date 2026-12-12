# Platform and CLI capabilities

This page describes implemented behavior and configured build targets. Dated test results, release runs, and remaining acceptance gaps belong in [acceptance traceability](acceptance-traceability.md). A passing package self-test establishes what that test exercised on its runner; it does not certify every OS version, desktop environment, or endpoint.

## Platform behavior

| Capability | Windows | macOS | Linux |
| --- | --- | --- | --- |
| Desktop UI | PySide6 desktop and tray integration | PySide6 desktop and tray integration | PySide6 desktop and tray integration; runtime desktop libraries are required |
| Optional CI workflow | `windows-latest` | ARM64 `macos-15` and Intel `macos-15-intel` | `ubuntu-24.04` |
| On-demand package builds | x64 installer, portable ZIP, single-file EXE | ARM64 and Intel DMGs on `macos-15` / `macos-15-intel` | x86-64 AppImage and DEB on `ubuntu-24.04` |
| Native daemon registration | Calls Mutagen `daemon register` / `unregister`; reads HKCU Run status | Calls Mutagen `daemon register` / `unregister`; reads `~/Library/LaunchAgents/io.mutagen.mutagen.plist` | Disabled and rejected as unsupported by the adapter; configure startup outside MutaUI |
| File-manager routing | Optional Explorer Send To shortcut | Launch flags available; no Finder service installer in this repository | Optional per-user Nautilus, Dolphin, and Nemo integration |
| Profile directory | `%APPDATA%\MutagenControl` | `~/Library/Application Support/MutagenControl` | `$XDG_CONFIG_HOME/MutagenControl` or `~/.config/MutagenControl` |

Daemon registration starts **Mutagen**, not the MutaUI window. MutaUI does not create a separate Linux systemd/XDG autostart service or its own macOS daemon launch agent. Read-only status checks do not start a stopped daemon. `MUTAGEN_CONTROL_CONFIG_DIR` overrides the profile location on every platform.

The sync detail and session context menu offer **Start at sign-in** when daemon registration can be configured. On Linux the detail explains the platform limit and keeps **Pause** and **Resume** available. When registration status is unknown, refresh daemon status before configuring startup.

See the [package compatibility reference](reference/compatibility-matrix.md) for artifact/runtime boundaries and the [installation guide](installation.md) for setup. The published v9.8.0 release includes packages from all four release runners; exact runs and release assets are linked in [acceptance traceability](acceptance-traceability.md).

## Feature boundaries

| Feature | Implemented behavior | Limit to keep visible |
| --- | --- | --- |
| CLI discovery | Finds the installed executable and reads its version and sync/forward create help | Mutagen is installed separately; a help response is not endpoint acceptance |
| Session inventory | Reads native sync/forward snapshots through the local CLI | Host grouping does not establish a network connection or resolve DNS |
| New sessions | Validates drafts, shows exact arguments, and applies the relevant risk/consent flow | Native option behavior still depends on the installed Mutagen version and endpoint |
| Session settings | Reads native values and stores local proposals | Saving a proposal alone does not change a running session |
| Sync and forwarding replacement | Reviews a replacement, checks installed CLI help and provenance, executes it, and verifies the result | Missing creation provenance, stale source state, or an unsupported option can block execution; see [controlled replacement](controlled-replacement.md) |
| Global/project YAML | Previews validated changes, checks for intervening edits, and saves the file | No backup or extra approval dialog; saving does not recreate existing sessions |
| Project hooks/commands | Shows exact native action and project commands before consent | Hooks and custom commands can execute shell code |
| SSH Profiles | Reads local OpenSSH configuration; explicit option resolution and connection test | Does not edit SSH config or `known_hosts` |
| Remote conflict inspection | Explicit bounded Paramiko SFTP read into a temporary local copy | Existing host-key trust and a selected key are required; no remote write or two-remote-copy diff |
| Manual conflict resolution | Read-only conflict inspection and advisory recommendations | Manual file writes are disabled on all platforms. See the [resolver safety gate](manual-conflict-resolution.md). |
| Recovery | Monitor-only default, assisted recommendations, and budgeted Auto-safe status refreshes; explicit recovery of interrupted replacements/project actions | Auto-safe reads status only. Recovery checks exact IDs and durable receipts; unknown creation outcomes remain blocked for manual review |
| Portable data | Imports/exports profiles, ignore presets, and selected preferences | Does not back up Mutagen state/history; the UI does not apply the schema's project-reference field |

## Version and verification policy

- Dependency versions come from `pyproject.toml` and `uv.lock`; regenerate the pinned `requirements*.txt` exports after changing them.
- The repository pins PySide6 Essentials 6.8.3 and Python 3.12. Do not substitute the minimum version advertised by an unrelated Qt release for an application support claim.
- CI pins Mutagen 0.18.1 for its isolated integration fixtures. This is a test input, not a statement about the latest upstream release or a supported range.
- Inspect installed CLI help for options used in a create/replacement operation. Do not infer endpoint or platform behavior from the version string alone.
- Unknown native YAML fields are retained by the round-trip reader. MutaUI application settings use an allowlist and discard unknown keys; these are separate schemas.
- Keep historical receipts attached to the version, source SHA, runner, and scenario they tested. Use the current run's artifacts when assessing a new change.

Implementation references: `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `src/mutaui/adapters/mutagen_client.py` (`read_registration`, `prepare_daemon_plan`), `src/mutaui/adapters/settings.py`, and `src/mutaui/services/command_line.py`.
