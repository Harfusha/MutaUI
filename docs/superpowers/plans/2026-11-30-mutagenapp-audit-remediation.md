---
search:
  exclude: true
---

# MutagenApp 2026-11-30 Audit Remediation Plan

**Historical record — not current instructions.** This document preserves the scope, evidence, and plans recorded at the time. Its commands, completion claims, and agent handoff steps may be superseded. Use the [current guides and archive index](../../history.md) before acting on it.

> Execution plan for the audit remediation specification. Main agent owns all edits and integration.

**Spec:** `docs/superpowers/specs/2026-11-30-mutagenapp-audit-remediation.md`
**Candidate start:** `799ff1d46f8a6e2127fe34582de05daf9cc5815c`

## Constraints

- No live sessions, external files, release tags, or hosted release actions.
- Write regression tests before production changes.
- Keep manual conflict resolution fail-closed until concurrent writes can be preserved safely.
- One shared implementation for identity/fingerprint behavior; no parallel ignore lists.
- Hosted CI remains unverified until it runs against the resulting exact candidate SHA.

## Tasks

### 1. Conflict safety, convergence, and mode

- [x] Add regressions for concurrent target change on the production path, unhealthy post-flush rows, and exact mode under restrictive `umask`.
- [x] Keep manual writes disabled on platforms without a proven compare-and-recover contract; preserve testability without a public override.
- [x] Require healthy status, not paused, no last error, and a fresh conflict-free row before reporting verified convergence.
- [x] Set exact mode on the opened POSIX temporary file descriptor before syncing it.

### 2. Forward replacement and endpoint matching

- [x] Test shared socket settings in replacement and restore commands; reject incomplete translation before termination.
- [x] Test Docker user/authority/path boundaries and relative local paths against structured native endpoint fields.
- [x] Use one structured endpoint identity function for create post-checks; keep display formatting out of identity decisions.

### 3. Session freshness, settings import, async history, alerts

- [x] Add telemetry-only fingerprint cases across preview and reconfiguration; consolidate the filtering helper.
- [x] Test import followed by alert-rule save and favorite mutation; keep controls and memory synchronized.
- [x] Reproduce SQLite lock timeout; ensure a `False` clear result cannot be followed by a committed delete.
- [x] Test error → scanning → healthy recovery and explicit disappearance/termination/pause.

### 4. CI, packaging audit, and docs

- [x] Fix Windows-only ctypes typing without suppressing the portable static check.
- [x] Validate exact allowed platform skips; unexpected skips remain fatal.
- [x] Keep 95% Windows branch coverage; account for Windows-only skipped race paths with an explicit 94.8% POSIX threshold shared by the runner and acceptance report, with regression tests.
- [x] Update the secret baseline by verified finding identity; test GLIBC scanning on extensionless ELF executables.
- [x] Check `$LASTEXITCODE` after each PowerShell crash-recovery process in both workflows.
- [x] Reconcile English/Czech macOS packaging claims, signing/attestation claims, and macOS daemon-registration text.
- [x] Move manifest v2/v3 parsing to explicit install-time migration; normal install/uninstall require v4 and keep rollback/ownership checks.

### 5. Verification and handoff

- [x] Run focused regression groups, Ruff, formatting, strict mypy, docs/workflow checks, then full locally supported pytest.
- [x] Review diff for data loss, session termination ordering, and misleading success claims.
- [x] Record exact local receipts; mark hosted CI, live Mutagen, and physical platform checks unverified when unavailable.
- [x] Update the active Hub task and the prior 2026-11-29 plan receipt so completed claims match current evidence.

## Local verification receipt

- Windows runner: `1958 passed, 2 skipped, 1 warning`; total coverage `97.04%`, branch coverage `4441/4674 = 95.01%`; all local CI gates passed. The two skips are the POSIX-only mode test and the intentionally gated live manual-conflict test.
- Static checks: Ruff, format, mypy (116 files), settings reference, Markdown, strict MkDocs, source checks all passed.
- Security audit: 255 files scanned, 119 skipped, 0 findings.
- Secret baseline: 17 existing finding identities preserved; no added or removed finding; one reviewed checksum line number refreshed after the test insertion.
- Manual conflict writes remain disabled on all platforms. No documented compare-and-recover primitive proved safe against a racing writer; this avoids overwriting user data but leaves the UI feature unavailable.
- Hosted CI #139 on `708f77fe70d3c6dbd7ef17a1d17dc64c47da5da4`: Windows checks passed; Linux ran 1,957 tests with 4 exact platform skips but failed the old universal 95% branch threshold at 94.87% (4,434/4,674), because three Windows-only race tests do not execute there. CI #140 exposed a stale reviewed-checksum line number after the added threshold test; secret scanning requested that line-only baseline refresh. CI #141 on `a75428d5f251d63a659a1352a4d99decb202ebbc` passed Windows (1,959 tests, 2 skips, 95.01% branch coverage, packaged checks) and the Linux suite (1,958 tests, 4 exact skips, 94.87%; runner gate and OpenSSH host-key acceptance passed), but its acceptance report still required a universal 95%. The report now uses the shared 94.8% POSIX / 95% Windows threshold with regression tests; next exact-SHA hosted run is pending. Live Mutagen daemon convergence and macOS/Linux native GUI checks remain unverified.

## Hosted candidate follow-up

- CI #142 (`812bed7e61ecbdba588cf874cfa24d5bdae954d`) passed Windows checks and Linux logic/integration, acceptance report, and package build; Linux native-library audit failed because `ubuntu-latest` had migrated to Ubuntu 26.04 and bundled libraries required GLIBC 2.39–2.43, above the 2.38 audit floor.
- Pin Linux CI and release package-build matrix to Ubuntu 24.04; align audit, DEB dependency, and docs to GLIBC 2.39; add floor and workflow regression coverage.
- Local follow-up: 32 focused packaging/acceptance tests passed; static checks passed (Ruff, format, mypy, settings reference, Markdown, strict MkDocs, source checks); `git diff --check` passed.
- CI #144 passed on exact audit candidate `56574f1b154aa4bfa27be75db29353bfb3e70948`: Windows 1,962 passed / 2 skipped with 95.01% branch coverage; Ubuntu 24.04 1,961 passed / 4 skipped with 94.87% branch coverage. The Linux native-library audit, AppImage and DEB builds/self-tests, OpenSSH host-key acceptance, Windows package and crash-recovery checks, and dependency/YAML/secret gates all passed.
- Manual conflict writes remain disabled; safe recovery from concurrent target edits is still unproven. External SSH/network fault matrices, native desktop/accessibility/soak checks, and release acceptance remain separate gates; no release workflow or tag was run.
- CI #143 on `36ebca4ae0c456d927f95440c73d02077ea263e3` confirmed the Ubuntu 24.04 package audit path, but both OS test jobs stopped on a stale runner-matrix assertion in `tests/test_ci_release_separation.py`. Updated the assertion; 37 focused tests now pass. Push this correction and require a fresh exact-SHA CI run.
