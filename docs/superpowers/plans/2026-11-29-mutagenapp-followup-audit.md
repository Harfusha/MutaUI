---
search:
  exclude: true
---

# MutagenApp Follow-up Audit Implementation Plan

**Historical record — not current instructions.** This document preserves the scope, evidence, and plans recorded at the time. Its commands, completion claims, and agent handoff steps may be superseded. Use the [current guides and archive index](../../history.md) before acting on it.

## 2026-11-30 candidate status

The checklist below is the historical receipt for the 2026-11-29 candidate; it
does not prove the later audit remediation. Current local remediation and its
receipts are tracked in
[`2026-11-30-mutagenapp-audit-remediation.md`](2026-11-30-mutagenapp-audit-remediation.md).
The manual conflict writer remains fail-closed on every platform because no
compare-and-recover implementation has been proven safe against concurrent
writers. Do not treat this historical checklist as current release acceptance.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix all actionable findings from the 2026-11-29 audit and verify what this host can prove.

**Architecture:** Preserve current module boundaries. Fix shared parsing, path, fingerprint, and result contracts at their owning layers; adapt UI callers and CI recipes. Split work into independently testable batches.

**Tech Stack:** Python 3.12, pytest, Ruff, mypy, PySide6, Mutagen CLI, GitHub Actions, Windows build scripts.

**Spec:** `docs/superpowers/specs/2026-11-29-mutagenapp-followup-audit.md`

## Global Constraints

- Preserve user data and live Mutagen sessions.
- Never claim synthetic or unavailable native/platform evidence as live validation.
- Retain strict validation at trust boundaries.
- Avoid dependencies and broad GUI rewrites.

## Review Focus

- A parent directory changes after preflight; a manual conflict write must remain inside verified roots.
- Mutagen omits empty optional fields; ordinary native output must remain valid.
- Endpoint and telemetry fields vary by session type and during normal activity; creation and actions must stay truthful.
- An async/database/CI command fails quickly; UI/workflow must propagate that exact operation failure.
- Historical settings or a release tag differ from current checkout; migration/build must target the intended source without overwriting user data.

---

### Task 1: Conflict safety and native JSON contracts

**Files:** `conflict_resolver.py`, diagnostics controller, conflict resolution tests.

- [x] Add regressions for parent-directory substitution, omitted `labels`, omitted empty `conflicts`, malformed explicit values, incomplete/paused status.
- [x] Pin POSIX writes to the verified parent descriptor; keep Windows writes gated because no safe conditional destination replacement has been demonstrated.
- [x] Remove the caller-controlled `feature_enabled` override so no call site can bypass the platform safety gate.
- [x] Normalize only omitted optional native fields; retain rollback unless a fresh complete sync result confirms resolution.
- [x] Run focused conflict-resolution tests.

### Task 2: Forwarding replacement and endpoint identity

**Files:** forwarding configuration/reconfiguration, session actions, Mutagen client, client tests.

- [x] Add exported-shape forwarding fixture with endpoint metadata, shared socket, and Docker/SSH endpoint cases.
- [x] Separate metadata and transient state from captured configuration; preserve common socket.
- [x] Compare creation results using structured session-type-specific endpoint values.
- [x] Run focused client/reconfiguration tests.

### Task 3: Status, actions, and alerts

**Files:** Mutagen adapter, sync profiles, action preflight, session alerts, dependent UI/tests.

- [x] Cover all native sync and forwarding enum values plus textual aliases.
- [x] Normalize native statuses at adapter boundary and use normalized values in polling/UI/alerts.
- [x] Exclude mutable nested telemetry from action fingerprints while preserving identity/configuration checks.
- [x] Recover desktop alerts only from fresh healthy observations for the same session.
- [x] Run focused status/action/alert tests.

### Task 4: Settings, recorder, and migration follow-ups

**Files:** settings bundle controller, async recorder/logging controller, settings adapter/bootstrap, relevant tests.

- [x] Refresh existing settings controls after successful import.
- [x] Return committed clear-history outcome from that operation.
- [x] Migrate completed v1 markers without rereading old directories; allow rollback of valid schema-0 backups.
- [x] Preserve and surface startup recovery notice from first settings load.
- [x] Run focused settings/history tests.

### Task 5: CI and distribution gates

**Files:** `app.py`, benchmark, CI/security workflows, Windows build scripts, release workflow, native library audit, docs/tests.

- [x] Reproduce and fix Linux mypy guard, benchmark import root, and secret baseline drift after validating unchanged finding identity.
- [x] Fix both missing Windows PyInstaller `--paths src` recipes; make every test command failure stop its workflow.
- [x] Resolve release tag to one SHA and use it for checkout, checks, build, and publication.
- [x] Distinguish macOS unregistered from unsupported and enable only supported platform controls.
- [x] Scan all ELF executables/libraries in release payload and invoke the audit in release workflow.
- [x] Align macOS documentation with actual release support.
- [x] Run bounded lint/type/benchmark/workflow tests; record OS-only steps as unverified when unavailable.

### Task 6: Finish app facade cleanup

**Files:** `app.py`, imports/tests still using its re-exports.

- [x] Replace remaining test imports with owning modules and remove only obsolete exports.
- [x] Run import/API tests and relevant suite.

### Task 7: Integrated review and acceptance

- [x] Review diff for data-loss, scope, and workflow risks.
- [x] Run impacted tests, static checks, formatting, mypy, benchmark smoke, then full suite.
- [x] Record actual results and external blockers; leave no claim unsupported by a command or source.

## Verification receipt

- Full Windows suite: `1910 passed, 17 skipped, 1 warning` (`pytest -q --ignore=integration/ssh/test_host_key_acceptance.py`). Manual conflict resolver, Windows destination-sharing gate, path-pin and target-freshness tests, and UI tests passed; live Mutagen integration skipped.
- OpenSSH host-key/SFTP integration: `5 passed` in a disposable Linux Docker container using a read-only repository mount.
- Live Mutagen conflict convergence: `1 passed` against Mutagen 0.18.1 in a disposable Linux Docker container; both copies converged after flush.
- Live Mutagen daemon conflict convergence on Windows remains unverified because the CLI is not installed; Windows manual conflict writes remain gated.
- Static checks: `scripts/ci/run_static_checks.py` passed Ruff, formatting, mypy (115 source files), settings reference, Markdown scan, strict MkDocs build, and source/Qt checks.
- Focused Windows conflict resolver/UI run: `88 passed`; native Mutagen convergence is unavailable because the Windows gate and missing CLI both prevent it.
- Benchmark CLI smoke: `benchmarks/session_table_benchmark.py --help` passed.
- Windows one-file PyInstaller build (Python 3.12, `--paths src`) and packaged `--self-test` passed in a temporary output folder; existing `dist` artifacts were preserved.
- Git whitespace check: `git diff --check` passed.
- Hosted macOS release runners and native macOS Gatekeeper behavior remain unverified; this Windows host cannot provide those platform receipts.
- Windows manual conflict writes remain gated off. Native tests prove that holding the destination against rename makes `SetFileInformationByHandle` fail, while closing it leaves a same-file writer race; no compare-and-recover protocol has been proven safe with the active Mutagen session. The public API has no caller-controlled gate override.
