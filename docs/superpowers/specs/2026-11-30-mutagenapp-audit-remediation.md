---
search:
  exclude: true
---

# MutagenApp audit remediation specification

**Historical record — not current instructions.** This document preserves the scope, evidence, and plans recorded at the time. Its commands, completion claims, and agent handoff steps may be superseded. Use the [current guides and archive index](../../history.md) before acting on it.

## Purpose

Close every actionable source, test, CI, and documentation finding in the user-supplied audit dated 2026-11-30, reviewed against `master` commit `799ff1d46f8a6e2127fe34582de05daf9cc5815c`.

## Scope

1. **Conflict writes:** preserve concurrent edits or fail closed on every platform; keep manual resolution disabled until that guarantee is proven. Preserve the target's exact POSIX mode regardless of `umask`. Report convergence only after a fresh, healthy native observation; retain backups and distinguish an accepted flush from verified convergence.
2. **Forward replacement:** carry common socket options through replacement and restoration; reject unrepresentable configs before terminating the live session.
3. **Freshness and endpoint identity:** share one stable session fingerprint across action and reconfiguration paths, excluding runtime counters. Compare normalized structured endpoints; handle Docker user/path delimiters and relative local paths.
4. **Settings and history:** refresh every imported alert control and the in-memory/persisted favorites set. A timed-out history clear must not delete later while reporting failure; cancel before commit or expose a pending result.
5. **Recovery alerts:** retain incidents through observed busy states such as scanning/connecting, then recover only on healthy observation; discard absent, terminated, and paused sessions.
6. **CI checks:** make Linux typing pass; account only for explicit platform-specific skips; refresh the secret baseline after confirming finding identity; inspect GLIBC requirements for every ELF; stop after each failed PowerShell process.
7. **Documentation and migration:** align macOS and release-attestation claims with the actual workflow, correct macOS registration text, and expose Linux file-manager v2/v3 migration as an explicit action so normal install/uninstall accepts only v4.

## Safety and evidence

- No live Mutagen session, user data, release tag, or hosted release is mutated for validation.
- Preserve exact-session targeting, ownership checks, audit logging, and rollback behavior.
- Add focused regression coverage for every repaired path; run static gates and the full locally supported suite.
- Report platform, live CLI, hosted CI, physical UX, signing, and release evidence only when observed on the exact candidate.

## Acceptance

- Every scoped regression test passes and previously passing adjacent tests remain green.
- Ruff, formatting, strict mypy, docs checks, workflow checks, and full local pytest pass where supported.
- CI skip validation rejects unknown skips and accepts only named platform-required skips.
- Unsupported or unprovable safety behavior remains gated, with an explicit user-facing explanation.
- Documentation and plan receipts state actual evidence and unresolved external gates without implying release acceptance.
