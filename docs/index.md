# Mutagen Control documentation

MutaUI is a desktop interface for the native Mutagen CLI. Mutagen owns synchronization and forwarding; MutaUI provides configuration, session controls, diagnostics, and optional desktop integrations.

## Choose a starting point

| Goal | Guide |
| --- | --- |
| Install or upgrade | [Installation](installation.md), [Windows](getting-started/windows.md), [macOS](getting-started/macos.md), [Linux](getting-started/linux.md) |
| Create a first session | [First sync](getting-started/first-sync.md), [Basic and Advanced](getting-started/basic-vs-advanced.md) |
| Use sessions, profiles, and projects | [User guide](user/index.md) |
| Configure native Mutagen behavior | [Advanced configuration](advanced/index.md), [settings reference](settings-reference.md) |
| Investigate a failure | [Session Doctor](user/session-doctor.md), [troubleshooting](troubleshooting.md), [backup and recovery](troubleshooting/backup-and-recovery.md) |
| Understand supported behavior | [Capabilities](capability-matrix.md), [compatibility](reference/compatibility-matrix.md), [privacy](privacy.md) |
| Develop MutaUI | [Developer guide](developer/index.md), [implementation map](implementation-inventory.md) |
| Build a local package | [Build commands](developer/build-and-release.md) |

## Configuration and conflict boundaries

Application preferences, native global YAML, project YAML, and running session state are separate. A new connection profile does not rewrite an existing session. Supported standalone changes use [controlled replacement](controlled-replacement.md); project changes use the [project editor and actions](project-yaml-editing.md).

[Conflict inspection](conflict-inspector.md) is read-only until a separately reviewed operation is selected. Optional [remote inspection](security/remote-inspection.md) opens a consented SSH/SFTP connection. [Manual resolution](manual-conflict-resolution.md) is limited to the supported local/local Windows path.

## Project status

The [roadmap](roadmap.md) lists current product limitations. Local development does not require reports, approvals, or release evidence.

Old audit reports and plans are historical records, not current work instructions. See the [screenshot gallery](screenshots.md) for UI examples.
