# MutaUI roadmap

This page lists product work that can still change behavior. Local development
has no approval or verification gates.

## Current product boundary

Manual conflict resolution currently supports local/local conflicts in
`two-way-safe` (either winner) and `one-way-safe` (ALPHA only) on macOS,
Windows, and Linux. It rechecks the exact conflict, rejects known overlapping
sessions, atomically replaces one copy, and verifies Mutagen convergence. Independent
Mutagen clients are not globally locked; close clients that can touch the paths
before use. Unknown modes and remote endpoints remain read only.

## Run

Use `uv run python app.py --demo` for synthetic sessions or `uv run python app.py`
for the installed Mutagen CLI.
