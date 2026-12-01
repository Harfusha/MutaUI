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
- **Resolve selected conflict…** is available on Windows through the
  [manual resolution](manual-conflict-resolution.md) flow. It supports one
  regular file on each side of a non-project local/local sync, with fresh native
  evidence, backups, and exact-session confirmation. It is unavailable on Linux
  and macOS; remote files and directory conflicts cannot be resolved here.
- **Manage advice rules…** configures optional exact-path
  [recommendations](conflict-recommendations.md). Advice never applies a choice
  automatically.

Remote inspection, comparison, and manual resolution are separate actions with
different scopes. Fetching or comparing a remote copy does not enable writing it
back to the endpoint.
