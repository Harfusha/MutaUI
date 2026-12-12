# Privacy and local data

This page describes implemented data flows and storage. It is a product inventory, not an independent privacy or legal review.

## Profile directory and local files

| Platform | Default directory |
| --- | --- |
| Windows | `%APPDATA%\MutagenControl`; without `APPDATA`, `~/.config/MutagenControl` |
| macOS | `~/Library/Application Support/MutagenControl` |
| Linux | `$XDG_CONFIG_HOME/MutagenControl`, or `~/.config/MutagenControl` |

`MUTAGEN_CONTROL_CONFIG_DIR` overrides the directory on every platform. Supported older profile locations are imported once at startup with a completion receipt; they are not continuously read as a second profile. See the [settings schema and migration](reference/app-settings-schema.md).

The directory contains local application data such as:

- `settings.json` and its recovery/migration backups: preferences, selected executable, favorites, notes, and session configuration proposals.
- `metrics.sqlite3`: process measurements, session history, and events.
- `connection-profiles.json`, `ignore-presets.json`, and `mutagen-projects.json`: reusable endpoint/configuration data and native project references.
- `session-provenance.json`: exact-ID session creation arguments used by reviewed replacement; it is excluded from portable export. The 8 MiB limit is checked before writes; invalid capacity is reported as an error. Archiving always retains inactive records in a separate private file, and never overwrites an existing archive.
- `.portable-import-transaction.json`: exact before/after local profile, project-reference and preference data for interrupted import recovery. It is removed after commit or successful rollback; a conflicting external edit preserves it for review. Per-file `.pre-import.<id>.bak` backups remain until you remove them.
- `.mutaui-profile.lock`: advisory coordination for application writers; it contains no profile data.
- `replacement-journal/`: bounded durable replacement records, including exact IDs and old/new creation arguments. Interrupted records remain for explicit review; up to 32 completed records are retained. These records are excluded from portable exports.
- `conflict-recommendations.json` and operation audit files: local conflict decisions and action records.

These files can identify local paths, endpoints, usernames, hosts, and projects. Some retain raw error or event text. MutaUI does not upload the profile directory or synchronize it to a MutaUI service. Mutagen sessions can independently transfer files through the configured endpoints.

## Network requests and external programs

Release checking is disabled by default. After the user enables and saves it, MutaUI can request public release metadata from GitHub. Its user agent contains the application version; its request payload does not contain session, endpoint, path, or device data. GitHub still receives normal network connection metadata. MutaUI does not download or install an update.

Normal monitoring queries the local Mutagen CLI/daemon. Read-only inventory and onboarding checks disable daemon autostart. Existing sessions may continue syncing independently of the window. The optional onboarding sync test uses temporary local folders and an isolated Mutagen data directory.

Two explicit SSH features have different implementations:

- **SSH Profiles:** reads bounded local OpenSSH configuration, can run local `ssh -G`, and offers a user-requested `ssh` connection test using batch mode and strict host-key checking. It does not edit SSH configuration or host-key files.
- **Remote Conflict Inspector:** uses Paramiko SFTP with an explicitly selected key and an existing trusted host key to read one approved remote file. The host receives an SSH connection and the selected file request. MutaUI does not write to the remote endpoint. Temporary inspection/diff copies are removed when the inspector closes. See the [remote inspection boundary](security/remote-inspection.md).

Native project hooks/custom commands run only after their preview and consent; those commands can perform their own filesystem and network operations. A user-selected external diff tool receives local conflict-copy paths.

## Export choices

- **Safe diagnostics** uses an allowlist and excludes session IDs and names, paths, hosts, authentication material and raw errors. It reports the OS family and application, Python and Qt versions. The exact OS release and Mutagen version are redacted. **Copy Safe Summary** copies a sanitized summary in the current app language.
- **Full session snapshots and raw diagnostics, including Session Doctor reports:** can contain local paths, endpoints, names, executable locations, and raw errors. Exporting or copying requires confirmation; the full snapshot preview can be truncated.
- **Session log snapshot:** omits event text and monitored log lines by default. Including either requires confirmation because raw logs may contain sensitive details.
- **Action History text export:** keeps the original event text, which may include local paths or raw error details. Unlike Safe diagnostics, it is not sanitized; review it before sharing.
- **Portable profile bundle:** includes connection profiles, ignore presets, project references, and selected preferences. Machine-local endpoint and project paths are redacted by default, while remote endpoint labels/paths, usernames, and tags can remain. Importing project references is optional and starts with every project skipped. Project YAML, hooks, lock files, and sessions are excluded. Export and importing selected preferences stop when local settings are incomplete instead of silently using defaults; a successful restore from the last-valid backup is allowed with a notice. See the [bundle schema](reference/profile-export-schema.md).

Monitored log lines are limited to their last 4096 bytes; a visible marker identifies truncation when gap annotations are enabled.

Exports are saved locally or copied to the clipboard; MutaUI does not automatically upload them. Review their contents before sharing. The Support Bundle dialog also offers a local self-check of paths, database integrity, runtime versions, and the Mutagen executable.

## Audit files and retention

| File in the profile directory | Contents | Rotation |
| --- | --- | --- |
| `mutagen-project-actions.jsonl` | Project creation/actions/YAML edits, source hashes, paths, and outcome records | Shared audit rotation |
| `mutagen-remote-inspection.jsonl` | Prepared/completed/failed SFTP inspections, target hashes, sizes, and host-key digest; no raw host/path/key names | Shared audit rotation |
| `manual-conflict-resolution-audit.jsonl` | Session ID, candidate hashes, selected side, and resolution outcome | Shared audit rotation |
| `session-replacement-audit.jsonl` | Plan/session IDs, phases, argument fingerprint, outcomes, and notes for sync/forward replacement | Shared audit rotation |

The shared `audit_retention.py` writer rotates an existing file once it has reached 5 MiB, **before the next append**, and keeps up to three numbered backups (`.1`, `.2`, `.3`). Each appended record is limited to 64 KiB of UTF-8 bytes, including its single LF terminator on every platform, so the active file can exceed 5 MiB by at most one record. Existing records with CRLF terminators remain readable and unchanged when new records are appended. Application writers use the profile lock during append and rotation. Linked files, reparse points, incomplete final records, and observed generation changes are rejected. These operational logs are separate from recovery journals; an advisory lock does not make external filesystem edits atomic with an append.

The gated manual-conflict prototypes can save original file contents and an integrity manifest in `mutaui-conflict-<hex>` directories under the selected backup location. Public manual conflict writes are disabled on all platforms, so do not expect the application to create or restore these files during normal use. If a prototype or prior candidate has already created recovery data, audit rotation and clearing UI logs or metrics do not remove it. Keep it until reviewed; treat it as sensitive local content.

## Source references

- Paths, migration, and settings recovery: `src/mutaui/adapters/settings.py`, `app.py::_prepare_profile_data`.
- History and provenance initialization: `src/mutaui/ui/main_window.py`.
- Local CLI polling: `src/mutaui/ui/controllers/snapshot_controller.py`, `src/mutaui/adapters/mutagen_client.py`.
- Optional network requests: `src/mutaui/services/update_checker.py`, `ssh_profiles.py`, and `remote_inspector.py`.
- Diagnostic exports: `src/mutaui/services/insights.py`, `src/mutaui/ui/controllers/diagnostics_controller.py`.
- Portable data: `src/mutaui/services/portable_bundle.py`, `src/mutaui/ui/controllers/settings_bundle_controller.py`.
- Audit and recovery storage: `src/mutaui/services/audit_retention.py`, `src/mutaui/services/replacement_journal.py`, `src/mutaui/projects/project_execution.py`.
