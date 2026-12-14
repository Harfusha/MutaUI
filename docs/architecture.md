# Architecture and command flow

MutaUI is a PySide6 desktop client for the locally installed Mutagen CLI. Mutagen owns synchronization and forwarding sessions. MutaUI stores its own preferences, creation provenance, diagnostics, and history separately.

## Execution paths

| User activity | Implementation path | Effect |
| --- | --- | --- |
| Inspect sessions | Qt controllers → `MutagenClient` → local Mutagen CLI/daemon | Read session snapshots; no separate GUI transport to those endpoints |
| Agent inspection and approved session actions | MCP stdio server → `MutagenClient` → local Mutagen CLI/daemon | Exact-ID reads; one-session actions require MCP user elicitation and fresh preflight; no network listener |
| Create or change a session | Validated draft/action plan → command preview → consent → CLI → refreshed session state | Mutagen creates, replaces, pauses, resumes, or terminates the selected sessions |
| Edit global/project YAML | YAML reader → validated diff → changed-source check → file write | Changes the selected configuration file; existing sessions are not silently rewritten |
| Run native project actions | Project preflight and hook preview → consent → Mutagen project CLI | Executes the selected project action, including displayed hooks/custom commands |
| Inspect an SSH profile | Bounded OpenSSH config reader → explicit `ssh -G` or connection test | Reads effective local options or opens a user-requested SSH test |
| Read a remote conflict copy | Conflict selection → key/target confirmation → Paramiko SFTP | Reads one approved file into a temporary local copy; does not write to the remote endpoint |
| Check for updates | Saved opt-in → GitHub release metadata request | Reports a newer release; does not download or install it |

## Data and command boundaries

- The GUI does not implement a second synchronization engine. Mutagen's CLI and daemon remain authoritative for sessions and transfers, including Mutagen's own remote agent.
- Normal inventory and host grouping do not open a separate SSH connection. The explicit OpenSSH and SFTP operations above are distinct features.
- Native commands use argument lists with shell parsing disabled. Mutagen project hooks and custom commands can execute shell code after their own preview and consent.
- Session actions use exact target IDs, applicable risk confirmation, stale-state checks, and outcome verification. Configuration proposals remain local until the reviewed replacement flow runs.
- MCP is a separate Mutagen client. Its changing actions require user elicitation, exact IDs, stale-state checks, and native post-checks; independent clients are not globally locked.
- Preferences, connection profiles, ignore presets, project references, creation provenance, and SQLite history are MutaUI data. Native YAML and Mutagen daemon state have separate ownership.
- GUI status polling and performance sampling are independent of Mutagen's file watching and sync cadence. Qt workers and the asynchronous history writer keep this work outside the main event loop.

The repository-root `ARCHITECTURE.md` maps these boundaries to source modules. See [architecture decisions](developer/architecture-decisions.md), [capabilities](capability-matrix.md), and [local data](privacy.md) for further detail.
