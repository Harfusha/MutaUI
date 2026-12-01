---
search:
  exclude: true
---

# MutagenApp Follow-up Audit Specification

**Historical record — not current instructions.** This document preserves the scope, evidence, and plans recorded at the time. Its commands, completion claims, and agent handoff steps may be superseded. Use the [current guides and archive index](../../history.md) before acting on it.

## Purpose

Resolve all actionable findings in the user-supplied 2026-11-29 audit against `c1ae4bd647e565bd6993682f05a7ba6c01f6f78d`. Preserve user data and session safety; keep Mutagen as the engine; validate native JSON shapes and complete production paths.

## Scope

1. Manual conflict resolution: prevent parent-path substitution from escaping verified roots; accept omitted optional native fields safely; reject malformed explicit fields; rollback only on verified unsuccessful completion.
2. Session replacement and creation: validate forwarding snapshots with metadata/state/config separated; preserve shared socket config; compare structured endpoints by session type and transport.
3. Session status/actions/alerts: normalize native status once at the adapter boundary; use stable action preconditions; alert recovery only after a fresh healthy observation.
4. Settings/history/migrations: refresh open settings widgets after import; report clear-history commit outcome; support completed v1 migration records and schema-0 rollback; surface startup recovery.
5. CI/distribution/release: fix Linux mypy and benchmark imports, refresh secret baseline only after confirming identity; align all Windows build recipes; preserve command failures; pin releases to resolved tag SHA; model macOS registration accurately; audit all ELF files in release artifacts; reconcile docs with shipped support.
6. Cleanup: remove obsolete app.py re-exports by updating callers/tests; converge status interpretations at the native boundary; consolidate duplicate build logic where it reduces drift.

## Constraints

- No real Mutagen sessions or external releases are mutated during tests.
- Do not weaken path, schema, or configuration validation.
- Keep the patch minimal and preserve unrelated behavior.
- Distinguish unit/fixture evidence from native Mutagen, platform build, and release evidence.

## Acceptance

- Regression tests cover each reported reproduction, including omitted native fields, mutable session telemetry, and Windows workflow failure propagation.
- Windows manual conflict writes remain gated unless replacement can preserve concurrent destination changes without exposing a transient replacement to the active sync session; regression tests verify the current Win32 sharing limitation.
- Focused tests, Ruff, formatting, mypy, benchmark smoke, and full local suite pass where supported.
- CI workflows validate against the actual checked-out/tagged commit; unavailable OS, CLI, credentials, or GitHub-hosted runs are recorded as unverified, not passed.
- All audit items are either fixed with evidence or explicitly documented with a concrete external blocker.
