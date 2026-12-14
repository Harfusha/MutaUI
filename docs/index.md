# Mutagen Control documentation

MutaUI is a desktop interface for the native Mutagen CLI. Mutagen owns synchronization and forwarding; MutaUI provides configuration, session controls, diagnostics, and optional desktop integrations.

## Choose a starting point

| Goal | Guide |
| --- | --- |
| Install or upgrade | [Installation](installation.md), [Windows](getting-started/windows.md), [macOS](getting-started/macos.md), [Linux](getting-started/linux.md) |
| Create a first session | [First sync](getting-started/first-sync.md), [Basic and Advanced](getting-started/basic-vs-advanced.md) |
| Use sessions, profiles, and projects | [User guide](user/index.md) |
| Connect a coding agent | [MCP agent control](user/mcp-agent-control.md) |
| Configure native Mutagen behavior | [Advanced configuration](advanced/index.md), [settings reference](settings-reference.md) |
| Investigate a failure | [Session Doctor](user/session-doctor.md), [troubleshooting](troubleshooting.md), [backup and recovery](troubleshooting/backup-and-recovery.md) |
| Understand supported behavior | [Capabilities](capability-matrix.md), [compatibility](reference/compatibility-matrix.md), [privacy](privacy.md) |
| Develop MutaUI | [Developer guide](developer/index.md), [architecture](../ARCHITECTURE.md) |
| Build a local package | [Build commands](developer/build-and-release.md) |

## Configuration and conflict boundaries

Application preferences, native global YAML, project YAML, and running session state are separate. A new connection profile does not rewrite an existing session. Supported standalone changes use [controlled replacement](controlled-replacement.md); project changes use the [project editor and actions](project-yaml-editing.md).

[Conflict inspection](conflict-inspector.md) shows native conflict metadata and supports manual local/local resolution on macOS, Windows, and Linux. MutaUI validates the selected files, replaces only the losing copy, then verifies Mutagen convergence. Close other Mutagen clients first; independent clients are not globally locked. Remote inspection remains read-only.

## Project status

The [roadmap](roadmap.md) lists current product limitations. See the [screenshot gallery](screenshots.md) for UI examples.
