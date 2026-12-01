---
search:
  exclude: true
---

# Phase 0 — baseline and gates (in progress)

**Historical record — not current instructions.** This document preserves the scope, evidence, and plans recorded at the time. Its commands, completion claims, and agent handoff steps may be superseded. Use the [current guides and archive index](../history.md) before acting on it.

Date: 2026-11-12. Baseline: `master` at `9b5718a5f4dec6fe8f3a93d3f5f2426941e56c25`.

## Scope delivered

- PR-001: created `docs/roadmap.md`, `docs/implementation-inventory.md`, `docs/capability-matrix.md`, and ADR-0001…0005. Inventory marks gaps and unverified claims explicitly.
- PR-002: missing numeric measurements no longer become zero in summaries; UI says “Not measured” for absent current values. Session table fitting caps at 520 px. Packaged self-test and workflow use the same explicit `RUNNER_TEMP` log path.
- PR-015: local versioned connection profiles support search, tags, favorites, safe duplication, guarded updates and creation-wizard defaults.
- PR-016: the SSH profile manager reads OpenSSH config and bounded includes, resolves local effective options with `ssh -G`, and offers a user-invoked test with batch mode and strict host-key checking. It never writes SSH files or reads private-key contents.
- PR-017: portable bundles use a version/checksum, strict validation, redacted local paths, stable-ID/semantic collision preview and explicit create/merge/skip choices. Legacy settings migration keeps exact backup bytes and has a guarded rollback action; import preserves local notes/history/binary and does not mutate Mutagen.

## Verification

- After PR-016, the isolated Python 3.12 suite reports 168 passed, 1 optional Mutagen CLI test skipped. SSH backend and Settings-flow tests passed; all SSH process calls are mocked, so no real host connection was attempted. A live Mutagen/SSH acceptance run remains open.
- PR-016: Ruff lint and format checks for changed Python files, strict-core mypy from the isolated Python 3.12 environment, `verify_source.py`, and `git diff --check` pass.
- PR-017 full isolated Python 3.12 suite: 182 passed, 1 optional Mutagen CLI test skipped, 76.82% total branch coverage (above 75% gate). Ruff, scoped formatting, strict core mypy, Markdown lint, settings-reference generation check, `verify_source.py`, and diff check pass. No real Mutagen session or history database was migrated during these tests.
- PR-018 implementation: versioned ignore-preset store, ordered rule validation, stale-write protection, staged `.gitignore`/`.dockerignore` conversion preview, unsupported-line skipping, possible `!` override warnings, approximate global-VCS/project-preset/session-draft explanation, wizard integration, portable import/export and manager UI. Actual installed-Mutagen pattern acceptance remains unverified.
- PR-019 implementation: read-only `mutagen.yml` import and project summary; sync/forward declarations, merged defaults and session settings, hooks, custom commands and unknown root keys are visible. Local project references use versioned JSON, strict validation, backups and stale-write rejection. Hash-debounced file/directory watching shows external diffs. Hooks and commands never execute; native YAML never rewrites. Mutagen CLI is absent, so runtime project health and native lock behavior remain unverified.
- PR-020 implementation: create new native project files only after YAML validation, with exclusive no-overwrite creation and local audit. `list`, `start`, `pause`, `resume`, `flush`, and named `run` have exact argv previews, source-hash preflight, explicit action consent, explicit shell-hook/custom-command consent, and project-list post-check. Reset/terminate stay unavailable until exact-target destructive controls exist. CLI is missing, so operation preflight and post-check tested only with fakes.
- Latest full isolated Python 3.12 run after PR-020: 214 passed, 1 optional Mutagen test skipped, 75.52% branch coverage (above 75%). Full Ruff, scoped format, strict mypy for `src/mutaui`, `verify_source.py`, and `git diff --check` pass. macOS/Linux CI and live Mutagen behavior remain unverified.

- `.venv\Scripts\python.exe -m pytest -q tests/test_insights.py tests/test_session_table_model.py tests/test_monitoring.py tests/test_mainwindow_flows.py --tb=short` — 39 passed.
- `.venv\Scripts\ruff.exe check app.py insights.py tests/test_insights.py tests/test_session_table_model.py` — passed.
- `git diff --check` — passed; Git reported only line-ending normalization warnings for edited files.
- Isolated Python 3.12.10 + PySide6 Essentials 6.8.3: `%TEMP%\mutaui-check312\Scripts\python.exe -m pytest -q tests --tb=short --cov --cov-branch --cov-report=term-missing:skip-covered` — 104 passed, 1 optional Mutagen CLI test skipped; 76.92% total branch coverage, above the current 75% gate.
- `.venv\Scripts\python.exe benchmarks/session_table_benchmark.py` — median model update + cell rendering: 10 rows 0.306 ms, 100 rows 3.320 ms, 500 rows 16.136 ms, 1,000 rows 28.737 ms on this Windows/Python 3.13.2 host. This is a local baseline, not the plan's reference-hardware result.
- PyInstaller 6.22.3 one-folder and one-file Windows builds both completed under Python 3.12.10; both packaged EXEs passed `--self-test` via `scripts/run-self-test.ps1`.
- The self-test runner now waits up to 120 seconds while watching for its completion log, avoiding false failures during slow startup. The app records startup stages for CI diagnosis.
- Full `.venv\Scripts\ruff.exe check .`, `verify_source.py`, and `git diff --check` passed.
- PR-003 partial: both CI workflows now upload JUnit reports; Windows build workflow also uploads coverage XML, even after a failed step. `yamllint` parsed both files with only the pre-existing GitHub `on:` truthy-key warning.
- PR-003 audit: `ruff format --check .` reports 36 legacy files needing formatting; `ruff check --select S .` reports 364 existing findings, including test assertions. Neither broad check is enabled until work is scoped to avoid a noisy mass rewrite.
- PR-003 security: selected Bandit-compatible Ruff rules are enabled in `pyproject.toml`; reviewed SQL-column and Mutagen subprocess exceptions are documented in `docs/security/static-analysis.md`. Full `ruff check .` passes; CLI tests now require explicit `shell=False`.
- PR-003 complete: Ruff lint/security rules, scoped format check, strict mypy for the extracted core, Markdown lint for `README.md` and `docs/`, and CI test/coverage artifacts are configured. Legacy-wide typing was not part of the extracted-core requirement.
- PR-004 complete: frozen/slotted domain snapshots recursively freeze native mappings; the Mutagen adapter preserves unknown fields while retaining exact IDs and sync/forward orientation. `LegacyMutagenExecutor` adapts the existing CLI without shell strings. Golden sync/forward fixtures and tests cover invalid IDs/labels, immutability and argv validation; no UI behavior changed.
- PR-003 tooling update: CI installs the bounded quality tool set, checks Ruff formatting on the extracted core only, runs Markdown lint on `README.md` and `docs/`, and keeps the default prose-length and ordered-list style exceptions explicit. The docs lint passes locally.
- Latest Python 3.12 full suite after typed-core additions: 112 passed, 1 optional Mutagen CLI test skipped; branch coverage 77.59% (threshold 75%). Ruff lint/format, strict mypy, Markdown lint, workflow YAML parse, `verify_source.py`, and `git diff --check` passed.
- PR-005 implementation: push/PR CI now has Windows, macOS, and Linux runners; optional local Mutagen integration is isolated under `RUNNER_TEMP`; each runner builds an onedir package and invokes the portable self-test helper. The helper passed against the existing Windows package locally. macOS/Linux builds and smoke results await GitHub Actions and are not claimed.
- A local Python 3.13.2 + PySide6 6.12.0 package failed `QtCore` DLL loading. Repeating with the project's Python 3.12/Qt 6.8.3 pins passed; no source workaround was added for the mismatched local environment.
- New regression tests prove `None` values are excluded from averages and current missing values remain unknown, and 1,000-row session tables stay bounded.
- PR-006: page route metadata is shared by the sidebar and header; Settings remains lazy without changing page order. PR-007 adds temporary Basic/Advanced navigation, validated theme/language settings, a first EN/CS catalog, and a light stylesheet palette. Current Python 3.12 suite: 121 passed, 1 optional CLI test skipped; 79.08% branch coverage. Ruff, scoped formatting, strict core mypy, `verify_source.py`, `git diff --check`, Windows one-folder build, and packaged self-test passed. Mac/Linux CI and full UI translation remain open.
- PR-008: first-run wizard checks version and sync/forward help with daemon autostart disabled; optional local smoke creates only under a temporary `MUTAGEN_DATA_DIRECTORY`, targets its exact session ID for cleanup, then stops that isolated daemon. Official install docs open only on user action. Python 3.12 suite: 125 passed, 1 optional CLI test skipped; 78.42% branch coverage. Windows one-folder build and packaged self-test passed. Live Mutagen execution remains unverified because the CLI is not installed here.

## Open work and limits

- PR-002 benchmark still covers 10/100/500/1,000 rows; local baseline recorded above, reference-hardware results still unavailable.
- PR-005 macOS/Linux native CI/package checks remain unverified until Actions runs. No cross-platform support claim is made.
- No cross-platform coverage, real Mutagen integration pass, SSH result, macOS/Linux package result or release readiness is claimed. Local branch coverage is 77.59%; the plan's 90%/95% and 100% safety targets remain open.
- PR-006…008 complete: lazy page shell, temporary Basic/Advanced navigation, themes/language, and onboarding with read-only CLI discovery and an explicit isolated local smoke flow. Live Mutagen sync remains unverified because Mutagen is not installed here.
- PR-009 complete: bilingual setting-help registry, generated app tooltips/reference documentation, and freshness validation.
- PR-010 complete: safe bounded YAML round-trip parser retains source bytes/hash and rejects invalid input without writing.
- PR-011 complete: Settings has global YAML load/edit, safe validation, diff review and explicit save; stale-file collision offers reload, manual merge against the new baseline, or cancel. Writes use a same-directory flushed temp, backup and atomic replacement; invalid source is never overwritten. Windows replacement was exercised, but ACL equivalence is not independently verified.
- Latest Python 3.12 suite: 162 passed, 1 optional Mutagen CLI test skipped. Strict mypy on `src/mutaui` passed. Reference hardware, live Mutagen, and macOS/Linux workflow evidence remain open.
- PR-012 complete: Sync Session Settings displays the exact native ID and a metadata-backed current/proposed-value matrix, including common and ALPHA/BETA fields. Proposals validate and persist only in MutaUI settings. Native session mutation and replacement are not exposed; installed-version capabilities are still unverified.
- PR-013 complete: Forward Session Settings displays source/destination socket values and validates proposal-only overwrite, owner, group and permission fields. Drafts use separate local settings. No active forwarding session is modified; endpoint/platform capability remains unverified.
- PR-014 complete: New Sync/Forward wizard follows Basic/Advanced mode, previews the exact argv list without a shell, validates inputs, offers ignore presets and confirms risky modes/public bind addresses.
- PR-015 complete: versioned local Connection Profiles support validated creation/defaults, tags, search, favorites, duplication, deletion and wizard selection. Corrupt/unsupported files are left untouched; existing Mutagen sessions are not affected.
