# MutaUI roadmap

This page tracks only work that can still change product behavior. Ordinary
local development needs no plan updates, test receipts, hash records, backups,
approval steps or release acceptance.

## Current local state

The Windows installer from source `e5e132b` completed successfully on this
machine. The installed app reports version 9.8.0. The installer did not launch
the app. No separate Windows machine or Mac is currently available; Docker is
available for Linux work.

## Open product work

- **Conflict resolution:** manual writes remain disabled. Mutagen has no
  daemon-wide session fence for independent clients, so MutaUI cannot safely
  guarantee exclusive replacement. Revisit only if Mutagen adds a usable fence
  or the protocol changes.
- **External connections and hooks:** source support exists; real SSH peers,
  host hooks and a representative sanitized incident were not available for
  hands-on use. These checks are optional for ordinary local use.
- **Native desktop behavior:** The session list emits a Qt accessibility
  announcement when a visible empty-state heading changes. Actual Windows
  screen-reader speech and installed desktop navigation remain unverified. The
  previous long-running soak ended when the machine rebooted. macOS hardware is
  unavailable; Docker can cover Linux-only work.

## Development

Run the app with `uv run python app.py --demo` for synthetic sessions in a
separate temporary profile. Use `uv run python app.py` for real sessions.

Tests, lint, coverage, CI and package checks are optional diagnostics. Run only
what helps with the issue at hand. See [optional checks](developer/testing.md)
and [build commands](developer/build-and-release.md).
