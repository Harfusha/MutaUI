# Working on MutaUI

Use [docs/roadmap.md](docs/roadmap.md) only for real open product work. Keep it short. Update user-facing documentation when behavior changes.

MutaUI (Mutagen Control) is a Python 3.12 / PySide6 desktop client for the native Mutagen CLI. [Contributing](CONTRIBUTING.md) covers setup; [Architecture](ARCHITECTURE.md) owns the module map.

## Work from the current source

- Preserve unrelated edits. Current source and configuration define behavior; old audits, plans, specifications, and dated handoffs are historical context unless this file or the current roadmap explicitly adopts them.
- Keep work proportional. A source checkpoint may be unfinished; say so plainly.
- Update the canonical guide when behavior changes. Keep EN/CZ UI and help aligned. Regenerate settings reference from its registry rather than editing generated rows.

## Main-branch-only workflow

Work only on the existing default branch (`master`). Do not create branches, worktrees, stashes or pull requests. Inspect the diff and preserve existing unique work before integration. Never force-push, reset or discard active WIP.

## Repository hygiene

- Track source, necessary configuration and documentation. Keep build output, caches, logs, binaries and personal data out of source control.
- Update `.gitignore` for new output paths. Never force-add generated outputs; preserve generated source files that the build contract intentionally tracks.
- Preserve existing user work. Do not reset, rewrite history, force-push, or delete an unverified branch, worktree, or artifact.

## Preserve product boundaries

- Mutagen owns native sessions. Use exact IDs; do not target unrelated sessions or substitute display names for IDs.
- Keep CLI/network work off the Qt event loop. Keep demo data isolated from real sessions; keep connection defaults/proposals separate from native state.
- Use explicit migrations and current-schema runtime reads. The owner accepts clean installs; do not make a local backup a prerequisite. Changes to live native sessions still follow their operation permissions.
- Settings writes do not keep recovery copies. Portable imports replace changed files one at a time without rollback; a failed import may be partial.
- Preserve privacy, SSH host-key verification and implemented capabilities. Manual conflict resolution supports local/local endpoints on Windows/Linux only; it verifies the exact conflict, rejects known overlapping sessions, uses atomic replacement with temporary recovery data, and verifies Mutagen convergence. Explain that independent Mutagen clients are not globally locked. Keep remote endpoints and macOS read-only.

## Local checks

Routine code or documentation changes need no test run, lint, report, backup,
hash pin, approval, CI run, receipt, audit, checklist, or per-change plan. Run a
check only when it answers a concrete question. Run the app when useful; use
demo mode for synthetic sessions.
