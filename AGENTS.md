# Working on MutaUI

Maintain [docs/roadmap.md](docs/roadmap.md) as the single live project plan. In the same commit as an implementation change, update the affected technical documentation and the live plan; remove verified-complete work instead of copying it into another checklist. Keep release-specific evidence and real acceptance requirements separate.

MutaUI (Mutagen Control) is a Python 3.12 / PySide6 desktop client for the native Mutagen CLI. [Contributing](CONTRIBUTING.md) owns setup and checks; [Architecture](ARCHITECTURE.md) owns the module map.

## Work from the current source

- Inspect the branch and diff; preserve unrelated work. Code, tests, lockfiles and workflows define current behavior. Historical audits/plans are evidence for their own revision, not extra requirements or current pass claims.
- Keep work proportional to the task. A source checkpoint may contain unfinished work; state that clearly. Do not require a new plan, audit document, or release receipt for an ordinary change. Store regenerable test reports and coverage dumps in CI artifacts/ignored output, not duplicate tracked files.
- Update the canonical guide when behavior changes. Keep EN/CZ UI and help aligned. Regenerate settings reference from its registry rather than editing generated rows.

## Main-branch-only workflow

Work only on the existing default branch (`master`). Do not create branches, worktrees, stashes or pull requests. Inspect ownership, ancestry, diff, working-tree changes and relevant tests before integrating existing unique work into `master`. Remove only proven redundant, clean items after preservation. Never force-push, reset or discard active WIP. Report blockers, preserve native session and data safety, and do not waive release acceptance.

## Repository hygiene

- Track source, necessary configuration and lockfiles, documentation, and intentionally maintained small fixtures. Do not commit build/install/release outputs, compiled binaries, downloaded dependencies, model weights, caches, logs, coverage, generated reports, backups, or dataset dumps.
- Put reproducible outputs in ignored build directories or immutable release/artifact storage. Consumers must use a pinned version and SHA-256; fetch lazily and verify integrity. Preserve rollback paths and licenses.
- Before every commit, inspect staged paths and file sizes. Reject generated artifacts; investigate any new file over 5 MiB or cumulative binary/generated data over 10 MiB. Keep unusually large additions only when they are indispensable source assets or fixtures, documented, and explicitly approved by the operator.
- Update `.gitignore` for new output paths. Never force-add generated outputs; preserve generated source files that the build contract intentionally tracks.
- Preserve existing user work. Do not reset, rewrite history, force-push, or delete an unverified branch, worktree, or artifact.

## Preserve product boundaries

- Mutagen owns native sessions. Use exact IDs and existing preview/preflight/consent; do not target unrelated sessions or substitute display names for IDs.
- Keep CLI/network work off the Qt event loop. Keep demo data isolated from real sessions; keep connection defaults/proposals separate from native state.
- Use explicit migrations and current-schema runtime reads; preserve originals/backups, stale-write and recovery checks.
- Preserve privacy, strict SSH host-key verification, explicit remote-inspection consent and implemented capabilities. Manual conflict writes remain disabled until safe concurrent replacement is demonstrated.

## Verification

Run focused tests for the changed behavior and relevant lint/type checks. For docs, check links, commands and only applicable documentation checks. Use actual application captures for UI changes; distinguish synthetic from native acceptance.

Use the full [test runner](docs/TESTING.md), locked dependencies and pinned Mutagen test CLI when claiming full platform verification. Use disposable folders, keys, endpoints and daemons, never the user's normal Mutagen profile. Full coverage, platform checks and package/native acceptance remain release gates, not prerequisites for saving unfinished source.

Report what actually ran, results and remaining blockers once; don't recreate historical evidence. A commit is not a release or deployment authorization.
