# Conflict Inspector

Open **Diagnostics → Conflict Inspector** to review conflicts from the latest
successful native `sync list` snapshot. The view groups conflicts by session and
relative path, supports text and session filters, and shows the exact session ID
and reported ALPHA/BETA changes. Mutagen can truncate large conflict lists;
MutaUI displays the native excluded count when present.

On Linux and Windows, opening the inspector also checks the `conflict-recovery` directory
beside the application settings in the background. If experimental recovery
records are present, **Review interrupted operations…** lists their session,
target, retained original, proposed file and backup locations. If records cannot
be read, the inspector shows their directory for investigation. Keep affected
sessions paused and preserve all current files while reviewing them; this view
does not pause sessions or restore files. The public manual writer remains
disabled and does not currently create these experimental records.
On Windows, the experimental journal is limited to fixed NTFS volumes and
requires a private directory owned by the current user; unsupported volumes or
unverified permissions are reported as a read error.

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
