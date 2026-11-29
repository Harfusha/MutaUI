# Privacy and local data

This page describes data flows implemented by MutaUI. It is a product inventory, not an independent privacy or legal review.

## Data stored on this computer

MutaUI stores settings under the `APPDATA` directory when set (on Windows, typically `%APPDATA%\MutagenControl`); otherwise it uses `~/.config/MutagenControl`. The settings file is `settings.json`; history and metrics use a local `metrics.sqlite3` database. Connection profiles and ignore presets use separate JSON files in the same directory. These files can contain local paths, endpoint names, hostnames, usernames, and other values the user entered.

MutaUI does not sync these settings, profiles, presets, or history to a MutaUI service. A sync session explicitly created through MutaUI may send or receive file contents through Mutagen and the configured endpoints; that transfer follows the selected Mutagen configuration.

## Network requests

Release checks are disabled by default. When the user enables and saves the setting, MutaUI may request public release metadata from GitHub. The request identifies the application version in its user agent. It does not include session, endpoint, path, or device data. MutaUI does not download or install an update.

During normal monitoring, MutaUI makes read-only local CLI queries to inspect the installed Mutagen daemon and session status. These queries do not upload data to a MutaUI service. Existing Mutagen sessions may continue syncing their configured endpoints independently of the MutaUI window. Session creation, reconfiguration, and recovery operations initiated in MutaUI use the installed Mutagen CLI and follow the selected endpoint configuration and consent flow.

The onboarding CLI version and help checks are read-only. Its optional sync test uses temporary local folders and a temporary Mutagen data directory; it does not use SSH or the existing Mutagen daemon.

## Export choices

- **Safe diagnostics:** uses an allowlist. It excludes session identifiers and names, paths, hosts, authentication material, and raw errors. The UI "Copy diagnostics" feature defaults to this safe sanitized summary.
- **Full session snapshot & diagnostics copy:** can contain local paths, endpoints, session names, binary locations, and daemon details. MutaUI previews it and asks for explicit confirmation before saving to disk or copying raw details to the clipboard.
- **Session log snapshot:** event messages and monitored log lines are omitted by default. Selecting either raw-text option prompts for confirmation because logs may contain paths, hostnames, usernames, or credentials. The user selects a local destination.
- **Portable profile bundle:** exports selected connection profiles, ignore presets, and safe preferences. It excludes the application binary, session notes, and history; import previews choices before writing local files.

MutaUI does not automatically upload these exports. Review each preview and save only to a location you control. See [troubleshooting and diagnostic exports](troubleshooting/debugging.md) for the available support data.

## Operational audit files and retention rules

MutaUI writes append-only JSONL operational audit records for high-impact actions:

- **Project action audits (`*.audit.jsonl`):** Records project action execution, preflight hashes, hook names, and post-check verification state.
- **Project YAML edit audits (`*.audit.jsonl`):** Records in-place YAML project modifications and backup creation.
- **Conflict inspection audits (`remote-inspection.audit.jsonl`):** Records SFTP connection attempts, target hashes, and host-key digests without logging private paths or credentials.
- **Manual resolution manifests & audits:** Records candidate hashes and atomic file replacement manifests in dedicated backup directories (`mutaui-conflict-<hex>`).

**Retention policy:**

- Each operational audit file is capped at 5 MiB.
- When reaching 5 MiB, the file is automatically rotated into up to 3 numbered backups (`.1`, `.2`, `.3`) with the oldest removed.
- Clearing the UI log stream or metrics view does NOT purge operational audit files, ensuring auditability and rollback data remain available for recovery.

## Source references

- Settings and history paths: `app.py` (`settings_path`, `MainWindow.__init__`).
- Routine local daemon polling: `app.py` (`MainWindow.refresh`) and `src/mutaui/adapters/mutagen_client.py`.
- Release metadata request: `src/mutaui/services/update_checker.py`.
- Safe diagnostics and log export allowlists: `src/mutaui/services/insights.py`.
- Portable export/import: `src/mutaui/services/portable_bundle.py` and `app.py`.
- Platform capability and acceptance limits: [capability matrix](capability-matrix.md) and [acceptance traceability](acceptance-traceability.md).
