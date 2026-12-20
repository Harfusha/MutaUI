# Platform and CLI capabilities

This page describes implemented behavior and configured package targets. Runtime details still depend on the installed OS, Mutagen CLI, desktop environment, and endpoint.

## Platform behavior

| Capability | Windows | macOS | Linux |
| --- | --- | --- | --- |
| Desktop UI | PySide6 desktop and tray integration | PySide6 desktop and tray integration | PySide6 desktop and tray integration; runtime desktop libraries are required |
| On-demand package builds | x64 installer, portable ZIP, single-file EXE | ARM64 and Intel DMGs on `macos-15` / `macos-15-intel` | x86-64 AppImage and DEB on `ubuntu-24.04` |
| Native daemon registration | Calls Mutagen `daemon register` / `unregister`; reads HKCU Run status | Calls Mutagen `daemon register` / `unregister`; reads `~/Library/LaunchAgents/io.mutagen.mutagen.plist` | Disabled and rejected as unsupported by the adapter; configure startup outside MutaUI |
| File-manager routing | Optional Explorer Send To shortcut | Launch flags available; no Finder service installer in this repository | Optional per-user Nautilus, Dolphin, and Nemo integration |
| Profile directory | `%APPDATA%\MutagenControl` | `~/Library/Application Support/MutagenControl` | `$XDG_CONFIG_HOME/MutagenControl` or `~/.config/MutagenControl` |

Daemon registration starts **Mutagen**, not the MutaUI window. MutaUI does not create a separate Linux systemd/XDG autostart service or its own macOS daemon launch agent. Read-only status checks do not start a stopped daemon. `MUTAGEN_CONTROL_CONFIG_DIR` overrides the profile location on every platform.

The sync detail and session context menu offer **Start at sign-in** when daemon registration can be configured. On Linux the detail explains the platform limit and keeps **Pause** and **Resume** available. When registration status is unknown, refresh daemon status before configuring startup.

See the [package compatibility reference](reference/compatibility-matrix.md) for artifact/runtime boundaries and the [installation guide](installation.md) for setup.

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
| Manual conflict resolution | Exact local/local conflicts in `two-way-safe` (either winner) and `one-way-safe` (ALPHA only) on Windows/Linux; atomic replacement and Mutagen convergence check | Other Mutagen clients are not globally locked; macOS, unknown modes and remote endpoints remain read-only. See [manual conflict resolution](manual-conflict-resolution.md). |
| Recovery | Monitor-only default, assisted recommendations, and budgeted Auto-safe status refreshes; explicit recovery of interrupted replacements/project actions | Auto-safe reads status only. Recovery uses exact IDs; unknown creation outcomes need operator review |
| Portable data | Imports/exports profiles, ignore presets, and selected preferences | Does not back up Mutagen state/history; the UI does not apply the schema's project-reference field |

## Settings behavior

Unknown native YAML fields are retained by the round-trip reader. MutaUI
application settings use an allowlist and discard unknown keys; these are
separate schemas.
