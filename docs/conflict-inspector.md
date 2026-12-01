# Conflict Inspector

Open **Diagnostics → Conflict Inspector** to review conflicts from the latest
successful native `sync list` snapshot. The view groups conflicts by session and
relative path, supports text and session filters, and shows the exact session ID
and reported ALPHA/BETA changes. Mutagen can truncate large conflict lists;
MutaUI displays the native excluded count when present.

Change kinds come from native `old`/`new` fields. Missing fields remain unknown.
Opening the inspector reads the loaded metadata; it does not fetch remote files
or choose a winning copy. A stale snapshot or one without a successful
observation time produces no current conflict rows. Refresh native status before
acting on a conflict.

## Available actions

- **Open ALPHA path / Open BETA path** opens an existing local path contained in
  that endpoint root. Traversal and symlinks escaping the root are refused.
- **Inspect ALPHA remote copy… / Inspect BETA remote copy…** explicitly reads one
  SSH conflict file through the separate SFTP inspector. You select a private key
  and confirm the host/path. The host must already be trusted in
  `~/.ssh/known_hosts`; the copy is limited to 2 MiB. See
  [remote inspection](remote-inspection.md) for supported endpoints and limits.
- **Compare with local copy…** is available after inspecting a remote copy when
  the other endpoint is local. It launches a selected diff executable with two
  temporary copies. See [copy comparison](conflict-diff.md).
- Selected conflict details explain why [manual file writes are disabled](manual-conflict-resolution.md)
  on every platform.
- **Manage advice rules…** configures optional exact-path
  [recommendations](conflict-recommendations.md). Advice never applies a choice
  automatically.

Remote inspection and comparison are read-only. Work on a separate copy before
deciding which changes to apply to an endpoint.
