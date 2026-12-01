# Conflict Inspector

Open **Diagnostics → Conflict Inspector** to review conflicts from the latest
successful native `sync list` snapshot. The view groups and sorts conflicts by
session and relative path, supports text and session filters, and shows the exact
session identifier plus the reported ALPHA/BETA changes. Mutagen may truncate
large conflict lists. MutaUI reports the native excluded count when present.

Change kinds come from native `old`/`new` fields. Missing fields remain unknown.
Open-path buttons require an existing local path contained within its endpoint
root. Use [remote inspection](security/remote-inspection.md) for an explicit,
read-only SSH/SFTP inspection.

The inspector hides conflicts when the native snapshot is stale or has no
successful observation time. The selected conflict shows why
[manual file writes are disabled](manual-conflict-resolution.md).
