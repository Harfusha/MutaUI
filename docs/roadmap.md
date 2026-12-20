# MutaUI roadmap

This page lists product work that can still change behavior. Local development
has no approval or verification gates.

## Current product boundary

Manual conflict resolution currently supports local/local conflicts in
`two-way-safe` (either winner) and `one-way-safe` (ALPHA only) on Windows
and Linux. It rechecks the exact conflict, rejects known overlapping
sessions, atomically replaces one copy, and verifies Mutagen convergence. Independent
Mutagen clients are not globally locked; close clients that can touch the paths
before use. On macOS, for unknown modes and for remote endpoints, conflicts remain read-only.

## Agent access

The optional MCP server now covers diagnostics, settings, configuration, projects,
profiles, event history, bounded approved log reads, portable bundle import/export,
ignore conversion and explanation, local and SSH conflict inspection, and replacement
and project-action recovery. Keep each write behind user elicitation and the same
exact-target/freshness checks as the corresponding MutaUI workflow. A dedicated
console release transport is available through `build_mcp.cmd`. Remaining limits:
automatic conflict-recovery journal replay still needs operator review of affected
files. `get_resource_history` reads persisted GUI CPU/RAM samples; it cannot report
an instantaneous live process sample from the separate MCP process.

## Run

Use `uv run python app.py --demo` for synthetic sessions or `uv run python app.py`
for the installed Mutagen CLI.
