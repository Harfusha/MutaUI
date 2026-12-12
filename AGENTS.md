# Working on MutaUI

Use [docs/roadmap.md](docs/roadmap.md) when it helps coordinate ongoing work. Update user-facing documentation when behavior changes; ordinary changes need no plan update or acceptance report.

MutaUI (Mutagen Control) is a Python 3.12 / PySide6 desktop client for the native Mutagen CLI. [Contributing](CONTRIBUTING.md) owns setup and checks; [Architecture](ARCHITECTURE.md) owns the module map.

## Work from the current source

- Inspect the branch and diff; preserve unrelated work. Code, tests, lockfiles and workflows define current behavior. Historical audits/plans are evidence for their own revision, not extra requirements or current pass claims.
- Keep work proportional to the task. A source checkpoint may contain unfinished work; state that clearly. Do not require a new plan, audit document, or release receipt for an ordinary change. Store regenerable test reports and coverage dumps in CI artifacts/ignored output, not duplicate tracked files.
- Update the canonical guide when behavior changes. Keep EN/CZ UI and help aligned. Regenerate settings reference from its registry rather than editing generated rows.

## Main-branch-only workflow

Work only on the existing default branch (`master`). Do not create branches, worktrees, stashes or pull requests. Inspect the diff and preserve existing unique work before integration. Never force-push, reset or discard active WIP.

## Repository hygiene

- Track source, necessary configuration and lockfiles, documentation, and intentionally maintained small fixtures. Do not commit build/install/release outputs, compiled binaries, downloaded dependencies, model weights, caches, logs, coverage, generated reports, backups, or dataset dumps.
- Put reproducible outputs in ignored build directories or immutable release/artifact storage. Routine local work needs no manually pinned hashes, rollback package, backups, or extra approval.
- Before every commit, inspect staged paths and file sizes. Reject generated artifacts; investigate any new file over 5 MiB or cumulative binary/generated data over 10 MiB. Keep only indispensable source assets and fixtures.
- Update `.gitignore` for new output paths. Never force-add generated outputs; preserve generated source files that the build contract intentionally tracks.
- Preserve existing user work. Do not reset, rewrite history, force-push, or delete an unverified branch, worktree, or artifact.

## Preserve product boundaries

- Mutagen owns native sessions. Use exact IDs and existing preview/preflight/consent; do not target unrelated sessions or substitute display names for IDs.
- Keep CLI/network work off the Qt event loop. Keep demo data isolated from real sessions; keep connection defaults/proposals separate from native state.
- Use explicit migrations and current-schema runtime reads. The owner accepts clean installs; do not make a local backup a prerequisite. Changes to live native sessions still follow their operation permissions.
- Preserve privacy, strict SSH host-key verification, explicit remote-inspection consent and implemented capabilities. Manual conflict writes remain disabled until safe concurrent replacement is demonstrated.

## Verification

Run the smallest useful check only when it answers a real question. Full
matrices, coverage, pinned test binaries and approval records are not a
prerequisite for normal development. [Testing](docs/TESTING.md) lists commands.
If run, use disposable folders, keys, endpoints and daemons. Distinguish source,
demo and live behavior. A commit does not install or deploy anything.
