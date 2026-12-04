# Live project plan

Implemented features are described in the [implementation map](implementation-inventory.md). This page records areas that still require environment-specific evidence or a separate product decision; it does not reopen historical work merely because an old checklist was unchecked.

## Open implementation — manual conflict resolution (P0)

Manual conflict writes remain **disabled on all platforms**. Existing resolver, journal and recovery components do not establish an exclusive live transaction.

- [ ] Obtain or implement a non-revocable fence that the Mutagen daemon and all clients honor during reconciliation; test competing CLI clients, overlapping sessions and recovery attempts. Keep writes disabled where that cannot be guaranteed.
- [ ] Windows: prove no-overwrite replacement, exact session/target identity, recoverable journal/backups, and recovery UI end-to-end with native race/fault tests. Current fail-closed/orchestration/resolver tests passed 170 tests at `ddc86f4` (28 platform skips); Windows journal/recovery fixtures passed 36 at `dc10f22` (46 Linux-only journal cases skipped). See the [GUI acceptance ledger](audits/2026-12-04-gui-acceptance-ledger.md). These fixtures do not prove a daemon-wide fence or complete live-session recovery.
- [ ] Linux: connect no-follow/no-replace primitives to complete transaction and recovery UI; test actual supported filesystems and daemon.
- [ ] macOS: verify a safe transaction including metadata and interruption handling, or explicitly leave writes disabled.
- [ ] Finish preview, exact consent, pause, journal, valid retained copy, truthful recovery states and EN/CZ accessible recovery UI. Exercise changed destinations, corrupted journals and interruption at each step. Never erase the only valid copy.

Upstream protocol evidence from Mutagen v0.18.1: [synchronization RPC schema](https://github.com/mutagen-io/mutagen/blob/v0.18.1/pkg/service/synchronization/synchronization.proto) exposes Create/List/Flush/Pause/Resume/Reset/Terminate, with no lease or atomic resolution operation; [daemon RPC schema](https://github.com/mutagen-io/mutagen/blob/v0.18.1/pkg/service/daemon/daemon.proto) exposes Version/Terminate; [daemon lock implementation](https://github.com/mutagen-io/mutagen/blob/v0.18.1/pkg/daemon/lock.go) says the lock allows only one daemon instance. Inference: this lock does not exclude other clients from session operations, so pause is not a write fence and a MutaUI-local lock cannot guarantee exclusion across independent clients or remote endpoints. Keep writes disabled until Mutagen provides a cooperative lease or another supported end-to-end fence is demonstrated, then test cross-client races and recovery. Mutagen documents pause/resume as user-managed session controls ([session management](https://mutagen.io/documentation/synchronization), [daemon](https://mutagen.io/documentation/introduction/daemon/)).

Rechecked against upstream `master` on 2026-12-04: the [current synchronization service](https://github.com/mutagen-io/mutagen/blob/master/pkg/service/synchronization/synchronization.proto#L653-L684) still exposes only Create/List/Flush/Pause/Resume/Reset/Terminate, and the [daemon service](https://github.com/mutagen-io/mutagen/blob/master/pkg/service/daemon/daemon.proto#L250-L256) only Version/Terminate. No public session lease, lock, or conditional conflict-resolution RPC is present. This confirms the public interface lacks a cooperative fence; it does not rule out undocumented/private mechanisms. Keep writes disabled until an end-to-end fence is demonstrated.

Technical detail: [manual-conflict audit](audits/2026-12-02-manual-conflict-zbyvajici-prace.md). This dated audit is evidence, not a second backlog.

## Open candidate and environment validation

| Area | What to establish | Existing starting point |
| --- | --- | --- |
| Native desktop experience | Clean-user launch, tray, file-manager visibility, upgrade/data retention, and keyboard/accessibility behavior on each intended desktop | [Platform matrix](reference/compatibility-matrix.md), [UI QA](ui-visual-qa.md) |
| Linux distributions | Target-distribution package/runtime and Nautilus/Dolphin/Nemo behavior beyond the Ubuntu CI environment | [Linux guide](getting-started/linux.md) |
| macOS hardware | Native Intel/Apple Silicon interaction, power events, and accessibility; hosted ARM64 and Intel package gates passed for [v9.8.0](acceptance-traceability.md#current-release-baseline-v980) | [Version-specific evidence](acceptance-traceability.md) |
| Mutagen and SSH combinations | Version, endpoint, host-key, reconnect, forwarding/socket, and latency scenarios actually intended for support | [Runtime tests](TESTING.md), [remote inspection](security/remote-inspection.md) |
| Diagnostics | `e42f167d` adds default-No consent before Session Doctor clipboard copy/report export, localizes human-readable output, and preserves endpoint-specific SSH remedies; `98ef1019` localizes derived session-state labels in user-facing views while keeping JSON values stable. Focused dialog/preferences/diagnostics suite passed 46 tests locally; sanitized real-incident comparison remains open. | [Privacy review](audits/2026-12-04-gui-acceptance-ledger.md#privacy-re-review-and-sanitized-incident-boundary), [Privacy](privacy.md), [Doctor](session-doctor.md) |
| Performance and long runs | Local offscreen measurement recorded on `ab37e9c` but not accepted as reference hardware; visible-window responsiveness, tray idle usage, and soak remain open | [Performance](developer/performance.md) |

These are validation scopes, not evidence that the corresponding implementation is missing. Record the commit, environment, scenario, and outcome when adding a receipt. Do not replace a missing native/manual observation with an old synthetic benchmark or hosted build result.

## Additional open validation

- [ ] For a requested release, run canonical source/static and Windows/POSIX/hosted gates on the exact candidate; preserve exact skip and current coverage policy. Earlier v9.8 release and subsequent Windows tests do not establish new release acceptance.
- [ ] Test native ignore ordering/negation, inherited TCP/Unix forwarding, current/previous Mutagen and mixed endpoint lifecycle; host-key rotation, reconnect/flapping, symlink containment and installed-user hook consent using disposable data.
- [ ] Validate 8/24/72-hour soak, memory/worker/window/FD leaks, retention/WAL recovery and missing samples on reference hardware. Unit-level performance, retention, async-recorder, and worker lifecycle tests passed (94) at candidate `31be8d66`; this does not establish soak or reference-hardware behavior (see the [GUI acceptance ledger](audits/2026-12-04-gui-acceptance-ledger.md)).
- [ ] Compare Session Doctor output with an operator-sanitized real incident and complete external privacy acceptance. Source-level safe-report allowlist, full-export consent, raw-log opt-in, and truncation/cap controls were reviewed and covered by focused tests; see the [GUI acceptance ledger](audits/2026-12-04-gui-acceptance-ledger.md). No real incident was available, so incident-grounded privacy completeness remains unverified.
- [ ] Clean-installed user workflows and accessibility: keyboard-only, focus, assistive technology, themes, EN/CS and supported DPI on target native OS; independent native Windows demo evidence is not a packaged user acceptance.
- [x] Cross-check Basic/Advanced modes and documented sync/socket option families against Mutagen v0.18.1 source. Modes and per-endpoint CLI flags match; configuration docs correctly mark runtime capability as CLI/endpoint dependent. Sources: [sync create flags](https://github.com/mutagen-io/mutagen/blob/v0.18.1/cmd/mutagen/sync/create.go), [forward create flags](https://github.com/mutagen-io/mutagen/blob/v0.18.1/cmd/mutagen/forward/create.go).
- [x] Reviewed all eight current user-guide pages against the capability matrix and implementation inventory. Fixed active v9.6.0 references to v9.8.0 and corrected Czech macOS CI coverage in `23ba4a2` and `f148c2d`. Strict MkDocs build passed; native usability and accessibility remain separate open gates above.

## Current release baseline

MutaUI v9.8.0 was published on 2026-12-03 from commit `97257f0a006da6d51db4d468fb35ac791e6e1810`. [Release workflow run 47202634119](https://github.com/Harfusha/MutaUI/actions/runs/47202634119) passed source security, all four build/test targets, canonical coverage aggregation, and publication. This closes the hosted release gates for that SHA; the native/manual validation areas below remain separate.

The post-release cross-platform master candidate `381ef0e42f56ec716a4e0bbb2fc9eafd86b31b9c` passed [Checks #219](https://github.com/Harfusha/MutaUI/actions/runs/47354389380): security, static checks, full test/package jobs on Windows, Ubuntu 24.04, macOS 15 ARM and Intel, and canonical four-target coverage. The latest private diagnostics fix is `98ef101908ffcdb7293bb653bbc845d39446848e`; its focused dialog/preferences/diagnostics suite passed 46 tests, Ruff check/format and strict MkDocs build passed locally. The current WSL2 instance cannot validate this candidate: default Python is 3.14.4, required 3.12 and `uv` are unavailable; no hosted CI ran for private commits, so Checks #219 remain bound to `381ef0e`. Full Windows suite at `9536c330c1bcba578c67f7addadbccc5d49c6faf` had 3,889 passed, 86 skipped, and 5 SSH setup errors because `sshd` is absent. Neither checkpoint is a new release; see the [GUI acceptance ledger](audits/2026-12-04-gui-acceptance-ledger.md) for exact evidence limits.

Current guide reconciliation in `23ba4a2` and `f148c2d` updates active installation/platform pages to v9.8.0 and aligns Czech macOS PR-runner text with `.github/workflows/ci.yml`. Historical v9.6.0 evidence remains explicitly version-pinned.

## Current product boundaries

Manual conflict writes remain disabled on all platforms until concurrent replacement is proven safe. Remote inspection stays read-only and conflict recommendations are advisory. Linux daemon registration is managed outside MutaUI, and no Finder/Services integration is shipped. See [capabilities](capability-matrix.md) before planning new support.

Distribution is unsigned; signing and notarization are not current release prerequisites. Release checks and package formats are defined by the current workflow and [release guide](developer/build-and-release.md). Creating documentation or a PR does not request a new release.

## Planning policy and history

The [historical archive](history.md) retains prior reports/specifications. The earlier [PR-001–041 roadmap](https://github.com/Harfusha/MutaUI/blob/1dd72baff4d80a7a7205d5be80b6ed96cc7bbfc8/docs/roadmap.md) remains available in Git history. This is the only live project backlog. Machine-owned Hub plans retain their task history; their recorded runs, pending signing steps, and old acceptance claims must be reconciled with current source and the user's current scope before being used.
