# Working on MutaUI

Use [docs/roadmap.md](docs/roadmap.md) only to track real open work. Keep it short. Update user-facing documentation when behavior changes; ordinary changes need no plan, receipt, audit, or acceptance report.

MutaUI (Mutagen Control) is a Python 3.12 / PySide6 desktop client for the native Mutagen CLI. [Contributing](CONTRIBUTING.md) covers setup and optional diagnostics; [Architecture](ARCHITECTURE.md) owns the module map.

## Work from the current source

- Inspect the branch and diff; preserve unrelated work. Code, tests, lockfiles and workflows define current behavior. Historical audits/plans are evidence for their own revision, not extra requirements or current pass claims.
- Keep work proportional to the task. A source checkpoint may contain unfinished work; state that clearly. Do not require a new plan, audit document, or release receipt for an ordinary change. Store regenerable test reports and coverage dumps in CI artifacts/ignored output, not duplicate tracked files.
- Update the canonical guide when behavior changes. Keep EN/CZ UI and help aligned. Regenerate settings reference from its registry rather than editing generated rows.

## Main-branch-only workflow

Work only on the existing default branch (`master`). Do not create branches, worktrees, stashes or pull requests. Inspect the diff and preserve existing unique work before integration. Never force-push, reset or discard active WIP.

## Repository hygiene

- Track source, necessary configuration and documentation. Keep build output, caches, logs, binaries and personal data out of source control.
- Routine local work needs no manually pinned hashes, rollback package, backups, approval, test report or acceptance receipt.
- Update `.gitignore` for new output paths. Never force-add generated outputs; preserve generated source files that the build contract intentionally tracks.
- Preserve existing user work. Do not reset, rewrite history, force-push, or delete an unverified branch, worktree, or artifact.

## Preserve product boundaries

- Mutagen owns native sessions. Use exact IDs; do not target unrelated sessions or substitute display names for IDs.
- Keep CLI/network work off the Qt event loop. Keep demo data isolated from real sessions; keep connection defaults/proposals separate from native state.
- Use explicit migrations and current-schema runtime reads. The owner accepts clean installs; do not make a local backup a prerequisite. Changes to live native sessions still follow their operation permissions.
- Settings writes do not keep recovery copies. Portable imports replace changed files one at a time without rollback; a failed import may be partial.
- Preserve privacy, SSH host-key verification and implemented capabilities. Manual conflict writes remain disabled until safe concurrent replacement is demonstrated.

## Verification

Checks are optional. Run one only when it helps answer a real question. No
test suite, linter, coverage target, release matrix or approval record gates
local work. [Testing](docs/TESTING.md) keeps optional commands. Use demo mode
for casual UI inspection. A commit does not install or deploy anything.
