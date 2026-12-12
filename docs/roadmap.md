# Acceptance criteria and evidence

This project plan records remaining requirements, acceptance criteria, and dated evidence. See the [implementation map](implementation-inventory.md) for delivered features. Hub plan `plan_3633c4195d5e` tracks execution status and ownership for this work.

## Manual conflict resolution acceptance (P0)

Manual conflict writes remain **disabled on all platforms**. Existing resolver, journal and recovery components do not establish an exclusive live transaction.

Exact-current-candidate Windows fail-closed check on product-source HEAD `6ad49ecc700828317d3611b95ed7b180c2b05e75`, Python 3.12.10: four focused resolver/UI tests passed (1.27s). They verify the production gate rejects before native digest/flush callbacks, leaves both fixture copies, audit and backups untouched, cannot be enabled by a caller, and the UI gate returns before constructing a Mutagen client. This proves the disabled default only; it does not prove a safe writer or daemon-wide exclusion.

On exact local `master` HEAD
`eb5e97811aa0ba7bf221dd99c8a62233e93ceab3`, Windows Python 3.12.10 ran
`tests/test_endpoint_chooser_ui.py`, `tests/test_empty_state_truthfulness.py`,
and `tests/test_manual_conflict_resolution_ui.py`: 32 passed in 3.41s. This
includes the Czech dialog-title regression. It first failed on the English
title, then passed after the translation change. Manual-conflict tests mock
Mutagen and consent; no live conflict write ran. The offscreen checks do not
prove native screen-reader behavior. Manual writes remain disabled pending the
fence and recovery proof above.

On exact local `master` commit
`efecc18d83ae28ebcde5f9ec215073fc3107fffa`, Windows Python 3.12.10 ran
`tests/test_conflict_inspector_dialog.py`: 38 passed in 1.07s. Coverage includes
English/Czech remote-inspection and external-diff error titles, the unavailable
local-path message, and the external-diff picker title. All paths use local
fixtures or mocks; no SSH inspection or external diff process was started.

- [ ] Obtain or implement a non-revocable fence that the Mutagen daemon and all clients honor during reconciliation; test competing CLI clients, overlapping sessions and recovery attempts. Keep writes disabled where that cannot be guaranteed.
- [ ] Windows: prove no-overwrite replacement, exact session/target identity, recoverable journal/backups, and recovery UI end-to-end with native race/fault tests. On exact candidate `dfc52eeb30bd0e0c5a79aa81bc2aec404e85db99`, Windows Python 3.12.10 passed 221 tests with 28 skips across `test_conflict_resolver.py`, `test_conflict_recovery_portable.py`, and `test_conflict_recovery_windows.py` (2026-12-08). These include fail-closed identity guards and disposable fixtures; they do not prove cross-client daemon fencing or complete live-session recovery. See the [GUI acceptance ledger](audits/2026-12-04-gui-acceptance-ledger.md).
- [ ] Linux: connect no-follow/no-replace primitives to complete transaction and recovery UI; test actual supported filesystems and daemon. On exact candidate `dfc52eeb30bd0e0c5a79aa81bc2aec404e85db99`, Ubuntu 24.04.5 WSL2 with supported Python 3.12.3 ran `test_conflict_recovery_posix_portable.py`, `test_conflict_resolver.py`, and `test_conflict_recovery_journal.py`: 220 passed, 25 Windows-only skips (2026-12-08). Follow-up on `bf608445bedf3d6c3b6e0350862aa993e3fb07fe`, Ubuntu 24.04 WSL2 / Python 3.12.3 / `/tmp` ext4, ran `test_conflict_recovery_posix_portable.py` and `test_conflict_resolver.py`: 174 passed, 25 skipped. These are fixture results, not native desktop, every supported filesystem, or live-daemon acceptance.
- [ ] macOS: verify a safe transaction including metadata and interruption handling, or explicitly leave writes disabled.
- [ ] After a daemon-wide fence exists, prove the complete user flow: preview and exact consent, pause, journal, retained valid copy, truthful recovery state, and accessible EN/CZ recovery UI. Current fixture tests exercise gated components with simulated snapshots and temporary files; production writes remain disabled, so they do not prove complete live-session recovery. Exercise changed destinations, corrupted journals, and interruption at each boundary; preserve at least one valid copy.

On local `master` HEAD `c44c04a96035890c84eb1068356308be2d2c7cc9`,
`test_paused_local_session_stays_paused_after_daemon_restart` passed 1/1 in
0.98s with the SHA-256-pinned Mutagen 0.18.1 Windows CLI
`D9829413DFD47304DED128FB6696C92E9726C0DAFD95C46F1909443EE17299FF`. The test
used a temporary daemon data directory and disposable endpoints, paused one
exact session, restarted its daemon, then verified the session stayed paused
and both the destination and quarantined original retained marker bytes. This
supports isolated session persistence and data retention only; it does not
prove a daemon-wide fence, concurrent conflict replacement, or recovery UI.

On the current working tree based on `master` HEAD
`c44c04a96035890c84eb1068356308be2d2c7cc9`, the focused Qt offscreen command
`python -m pytest -q tests/test_empty_state_truthfulness.py tests/test_endpoint_chooser_ui.py tests/test_conflict_resolver.py`
passed 127 tests with 28 platform skips in 5.99s. This includes the empty-state
accessible-name and single-announcement checks, EN/CZ endpoint chooser
identity/draft behavior, and fail-closed production conflict-write guard. The
working tree also contains uncommitted changes to
`session_table_controller.py`, `localization.py`, and the two corresponding
test modules; this result applies to that working tree, not the clean commit or
a release candidate. Ruff check passed and Ruff format reported all four
changed Python files already formatted. Qt offscreen skips do not establish
native accessibility, cross-client conflict fencing, or release-platform
acceptance.

Follow-up on the same local `master` HEAD and working tree: the expanded Qt
offscreen command also included `tests/test_ui_formatting.py`,
`tests/test_ui_preferences.py`, and `tests/test_logging_controller.py`; it
passed 163 tests with 28 platform skips in 5.38s. This adds the EN/CZ session
detail/catalog checks and SQLite-backed Action History display/export/privacy
copy regression. It remains working-tree evidence, not a clean candidate or
native accessibility acceptance.

On source candidate `8c64a90c3d34bf341843919dc96b3000f55c533d`, Debian 13 / Python
3.12.16 in Docker image `python:3.12-slim`
(`sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b`),
`test_conflict_recovery_posix_portable.py`, `test_conflict_resolver.py`,
`test_conflict_recovery_journal.py`, `test_manual_conflict_resolution_ui.py`, and
`test_replacement_recovery_dialog.py` passed: 251 passed, 25 skipped.
`tests/test_ui_responsive.py` passed 43 tests; the EN/CZ `QSystemTrayIcon`
tooltip test passed 1 test. Qt used `QT_QPA_PLATFORM=offscreen`; filesystem
fixtures used Docker overlay storage. This does not establish native desktop,
system tray, supported filesystem, live daemon, or cross-client race acceptance.

On `f4bf533`, the full Windows runner passed 4,025 tests, recorded 86 skips and failed one case. `test_real_paused_session_survives_windows_journaled_install[external_resume_during_install]` observed the pre-existing losing bytes after the guarded operation stopped. Five focused repeats retained both backups, the quarantined original and the staged replacement. The corrected test checks the exact recovery record and those retained files. The staged replacement must remain uninstalled and the externally resumed session must keep its ID. All ten Windows NTFS cases passed after the test correction. A daemon-wide fence remains required before enabling manual conflict writes.

Upstream protocol evidence from Mutagen v0.18.1: [synchronization RPC schema](https://github.com/mutagen-io/mutagen/blob/v0.18.1/pkg/service/synchronization/synchronization.proto) exposes Create/List/Flush/Pause/Resume/Reset/Terminate, with no lease or atomic resolution operation; [daemon RPC schema](https://github.com/mutagen-io/mutagen/blob/v0.18.1/pkg/service/daemon/daemon.proto) exposes Version/Terminate; [daemon lock implementation](https://github.com/mutagen-io/mutagen/blob/v0.18.1/pkg/daemon/lock.go) says the lock allows only one daemon instance. Inference: this lock does not exclude other clients from session operations, so pause is not a write fence and a MutaUI-local lock cannot guarantee exclusion across independent clients or remote endpoints. Keep writes disabled until Mutagen provides a cooperative lease or another supported end-to-end fence is demonstrated, then test cross-client races and recovery. Mutagen documents pause/resume as user-managed session controls ([session management](https://mutagen.io/documentation/synchronization), [daemon](https://mutagen.io/documentation/introduction/daemon/)).

Rechecked against upstream `master` on 2026-12-08: the [synchronization service](https://github.com/mutagen-io/mutagen/blob/master/pkg/service/synchronization/synchronization.proto#L653-L684) exposes only Create/List/Flush/Pause/Resume/Reset/Terminate, the [daemon service](https://github.com/mutagen-io/mutagen/blob/master/pkg/service/daemon/daemon.proto#L250-L256) only Version/Terminate, and the [daemon lock](https://github.com/mutagen-io/mutagen/blob/master/pkg/daemon/lock.go#L288-L322) is held by one daemon instance. No public session lease, lock, or conditional conflict-resolution RPC is present. This confirms the public interface lacks a cooperative fence; it does not rule out undocumented/private mechanisms. Keep writes disabled until an end-to-end fence is demonstrated.

Technical detail: [manual-conflict audit](audits/2026-12-02-manual-conflict-zbyvajici-prace.md). This dated audit is evidence, not a second backlog.

## Candidate and environment acceptance criteria

Visual evidence note: an earlier 1280×800 handoff summarized the chooser and current status as `SYNC · … · Sledování změn`. Preserved `test-results/preserved-6618b0f-ui/candidate-endpoints-cs/page-09.png` shows the combo row and adjacent status label separately; `test_endpoint_session_selector_and_details_follow_language` on candidate `3c747ca` asserts status is absent from `endpoint_combo.currentText()` and present in the tooltip and adjacent `endpoint_status` label. This was a combined visual summary, not a row-format defect. The older screenshot predates the duplicate-name ID rule, so exact-candidate visual, keyboard and accessibility acceptance remains open.

Current source and `test_endpoint_chooser_ui.py` also cover the earlier untranslated-tooltip observation: duplicate names alone show abbreviated IDs while exact IDs remain in item data, tooltip and search role; forwarding type/status/source/destination labels are localized in EN/CZ (`Přesměrování`, `Stav`, `Zdroj`, `Cíl`). These offscreen checks do not establish native visual, keyboard or screen-reader behavior; those checks remain open.

Source-level accessibility check (2026-12-11): visible session-empty headings request one polite Qt announcement per localized text change; [EN/CZ offscreen checks](TESTING.md#accessibility-announcement-checks) cover hidden and unchanged states. This does not verify NVDA, JAWS, VoiceOver or native OS behavior; physical acceptance remains open.

Windows focused rerun on current `master` HEAD `becd2bd2fe1f582a9ef0324e3959ee2ff8b539fa`: `tests/test_empty_state_truthfulness.py::test_session_empty_state_change_announces_visible_heading_once` passed all four EN/CZ and visible/hidden cases (4 passed, 2.58s). The earlier Ubuntu Docker focused suite also passed this test; the separate full Docker run still has its recorded two PID 1/reaper failures and was not rerun with `--init`.

Ubuntu 24.04 Docker, exact local `master` candidate `1761d68e71dd75fb5b87a238240ca4d1e3134d92`, Python 3.12.3, PySide6 6.8.3 and pinned Mutagen 0.18.1: `tests/test_empty_state_truthfulness.py`, `tests/test_endpoint_chooser_ui.py`, and `tests/test_packaging_linux.py` passed (25 tests, 5.95s; 2026-12-11). This focused offscreen result verifies the Linux SHA-256 installer fallback and the visible empty-state announcement check; it is not the full Linux runner or native screen-reader acceptance. The read-only source mount emitted a pytest-cache write warning without test failures.

Full Linux runner follow-up on the same exact candidate (Ubuntu 24.04 Docker, Python 3.12.3, PySide6 6.8.3, pinned Mutagen 0.18.1) completed with exit 1: 4,035 passed, 101 skipped, 2 failed in 382.46s. Failures: `test_isolated_daemon_recovers_after_process_crash` timed out waiting for the killed daemon process; `test_parent_death_kills_leaf_while_add_path_holds_gil` reported an orphan watcher. This disposable container used a 1.8 GiB memory cap and no `--init`; `docker inspect` reported `OOMKilled=false`. During the run, `ps` showed defunct Mutagen/Python children adopted by the runner as PID 1. The watcher test uses `os.kill(pid, 0)`, which treats a zombie as present; this supports a Docker init/reaper mismatch hypothesis, but does not prove both failures environmental. Keep the full Linux runner unverified. JUnit and coverage outputs are preserved under ignored `test-results/linux-1761d68-full/`; rerun the two failures with `--init` when the Docker/RAM window is safe or on hosted Ubuntu before claiming a pass.

Focused diagnostic rerun: the same two failing tests passed (2/2, 3.22s) under Ubuntu 24.04 Docker with `--init`, PySide6 6.8.3 and Mutagen 0.18.1 on the same source candidate. This supports the PID 1 reaper explanation. The full Linux suite was not rerun with `--init`; its earlier exit 1 remains the recorded full-run result. JUnit: ignored `test-results/linux-1761d68-init-check/pytest.xml`.

Session-detail copy check on the working tree based on `master` HEAD
`c44c04a96035890c84eb1068356308be2d2c7cc9` found missing Czech translations
in nested records and empty metrics. The shared catalog now covers `Details
unavailable`, numbered `Item N` rows, `Not measured`, `Local path`, `Path`,
`Status`, and colon-only nested headings such as `Conflicts:`. An empty list
now renders as `No entries` / `Žádné položky`; an absent value remains distinct
as `No value` / `Neuvedeno`. `Not measured` is localized in both direct detail
rows and metric formatting. English output and raw values remain intact.
`tests/test_ui_formatting.py` and
`tests/test_ui_preferences.py` pass 34/34 on the working tree. A new catalog
regression also checks that all named format fields and their counts survive
English-to-Czech translation. Ruff check and format pass on the four checked
Python files. This is source-level copy QA, not a full visible EN/CZ review or
native screen-reader acceptance.

Action History copy check on the same working tree: `tests/test_logging_controller.py::test_action_history_localizes_display_but_keeps_stored_and_exported_text` passed 1/1. Recognized app-owned event text translates in the displayed row; SQLite input and `.txt` export retain the original text. This is a focused source regression, not visible screen-reader or full-page acceptance.

On exact local `master` candidate `a12cd50cd8fca204b88e6aaf6e9b49a8e24a99db`, the complete Windows runner with SHA-256-verified Mutagen 0.18.1 passed 4,051 tests and skipped 86 (4,137 total, zero failures/errors). Coverage was 96.93% overall and 7,517/7,904 branches (95.10%). `test-results/evidence.json` binds the local observation to this commit, Windows x64, CPython 3.12.10, the full `tests` suite, and a clean source tree. The 86 skips include POSIX filesystem semantics and the guarded manual-conflict write test. This is local Windows evidence, not native CI certification or cross-platform acceptance. Full static checks passed on `a12cd50`; `tests/test_mainwindow_flows.py` passed 491/491. Native platform, live SSH/hook, privacy-incident, assistive-technology, soak, and daemon-wide conflict-fence acceptance remain open.

The `.txt` export tooltip now warns in English and Czech that original events may include paths or error details. `docs/privacy.md` distinguishes this unsanitized Action History export from Safe diagnostics and asks users to review it before sharing. The localization and SQLite/export checks pass with the focused 36-test suite; native tooltip visibility remains part of desktop acceptance.

The [Connections guide](user/connections.md) describes the demo and unverified states shown by Endpoints and Servers. Desktop acceptance includes switching between English and Czech, comparing both endpoint kinds by keyboard, and checking that unavailable actions have a visible explanation. After losing the daemon, verify that retained endpoint details show neutral connection badges and that the refresh status stays compact. Demo session lists and history are covered in the [Overview guide](user/dashboard.md).

| Area | What to establish | Existing starting point |
| --- | --- | --- |
| Native desktop experience | Clean-user launch, tray, file-manager visibility, upgrade/data retention, and keyboard/accessibility behavior on each intended desktop | Windows source preview, 2026-12-09: native folder selection, file picker cancellation, JSON export, keyboard navigation, local sync creation/pause/resume and loopback TCP forwarding verified with an isolated Mutagen 0.18.1 daemon. Windows, 2026-12-10: the working tree based on `f8a8e83` ran outside demo with an isolated Mutagen 0.18.1 sync session. The source run captured 25 workspace and dialog states at 720 × 520 and larger, confirmed settings persistence and Global YAML preview cancellation, and checked compact onboarding and healthy Diagnostics. Windows portable follow-up below. [Platform matrix](reference/compatibility-matrix.md), [UI QA](ui-visual-qa.md) |
| Linux distributions | Target-distribution package/runtime and Nautilus/Dolphin/Nemo behavior beyond the Ubuntu CI environment | Exact local source `093877523719bf207562e488a4ccc215aa88f847`: Ubuntu 24.04 Docker built the AppImage and DEB, passed the bundle self-test, installed and self-tested both packages as a clean non-root user under Xvfb, then removed the DEB. SHA-256: AppImage `0bd988311193eaef8c55241eb41c0527b30e3b1ac475aa35f93aa3d1520832e8`; DEB `0205a168c978d737ae2eadb30846dfeac9268df03e7f2237d2dc3d92a4defbd2`. Exact HEAD `7cfba9e6836a82f514d4c4a2868d1ce9fc43452f` also passed `integration/linux` and `integration/ssh` (6 tests) on Ubuntu 24.04 Docker as a disposable non-root user with Mutagen 0.18.1. Exact HEAD `4dacc200035f80f25ac0bb2d42dd3de3bee468f8` passed `tests/test_linux_file_manager_integration.py` on Ubuntu 24.04 Docker as non-root (pytest exit 0, 50 passed); this validates generated hooks and ownership handling, not actual menu discovery in Nautilus/Dolphin/Nemo. Logs: ignored `test-results/docker-linux-acceptance-0938775-retry1/`, `test-results/docker-linux-integration-7cfba9e/`, and `test-results/docker-linux-file-manager-4dacc20/`. Supplemental Docker evidence only; Fedora 45 and native Nautilus/Dolphin/Nemo acceptance remain open. [Linux guide](getting-started/linux.md) |
| macOS hardware | Native Intel/Apple Silicon interaction, power events, and accessibility; hosted ARM64 and Intel package gates passed for [v9.8.0](acceptance-traceability.md#current-release-baseline-v980) | [Version-specific evidence](acceptance-traceability.md) |
| Mutagen and SSH combinations | Version, endpoint, host-key, reconnect, forwarding/socket, and latency scenarios actually intended for support | [Runtime tests](TESTING.md), [remote inspection](security/remote-inspection.md) |
| Diagnostics | Current 2026-12-07 changes clarify Session Doctor health (`cd7a532`), the overview score label (`177173b`), and allow-listed clipboard resource metrics (`b451ad2`). Sanitized real-incident comparison remains open. | [GUI evidence ledger](audits/2026-12-04-gui-acceptance-ledger.md#healthring-score-wording-2026-12-07), [Privacy review](audits/2026-12-04-gui-acceptance-ledger.md#privacy-re-review-and-sanitized-incident-boundary), [Privacy](privacy.md), [Doctor](session-doctor.md) |
| Performance and long runs | Exact candidate `dfc52eeb30bd0e0c5a79aa81bc2aec404e85db99`: Windows Python 3.12.10 passed 94 tests across the performance, advisor, tuning-dialog, retention, recorder, and worker-lifecycle suites (2026-12-08). This is unit/lifecycle preflight only; the earlier offscreen measurement on `ab37e9c` is not reference-hardware evidence. Visible-window responsiveness, tray idle usage, and soak remain open | [Performance](developer/performance.md) |

These are validation scopes, not evidence that the corresponding implementation is missing. Record the commit, environment, scenario, and outcome when adding a receipt. Do not replace a missing native/manual observation with an old synthetic benchmark or hosted build result.

## Additional acceptance criteria

- [ ] For a requested release, run canonical source/static and Windows/POSIX/hosted gates on the exact candidate; preserve exact skip and current coverage policy. Earlier v9.8 release and subsequent Windows tests do not establish new release acceptance. Remote CI run `48335145400` on `fe1e4ac834049f884cdf3385478f02459d2e7fe7` failed canonical aggregation because its artifacts contained `windows-x64`, `linux-x64`, and `macos-x64`, with the required `macos-arm64` bundle absent; this predates the current local candidate.
- [ ] Test native ignore ordering/negation, inherited TCP/Unix forwarding, current/previous Mutagen and mixed endpoint lifecycle; host-key rotation, reconnect/flapping, symlink containment and installed-user hook consent using disposable data.
  Exact candidate `6e4fefae5ebb115a18768a30e0a284872ca76045` passed five real synchronization scenarios on each of Mutagen 0.18.0 and 0.18.1 in network-isolated Debian 13 Docker. Dialog-generated rules kept their order and negation. A root-only Quick Ignore rule left the same name in a subdirectory eligible. Import and replacement arguments passed comma-bearing names literally. The destination files and the daemon's effective ignore list matched the preview. Disposable local sync leaves the remaining remote and desktop checks open.
  Windows local integration preflight on exact checkout `c8a60a68a66d83a112cec827024489b612931a52` / code candidate `dfc52eeb30bd0e0c5a79aa81bc2aec404e85db99` passed 28 tests with 1 intentional skip using isolated Mutagen v0.18.1 daemon fixtures. Release archive SHA-256: `76f8223d5e6b607efdd9516473669ae5492e4f142887352d59bc6934d1f07a2d`. This does not cover remote SSH or the other supported operating systems.
  On the current local `master` working tree based on HEAD `c44c04a`, `tests/test_mutagen_integration.py::test_real_mutagen_safe_report_export_uses_isolated_cli_snapshot` passed 1/1 in 1.28s with the verified pinned Mutagen 0.18.1 executable. The test set `MUTAGEN_DATA_DIRECTORY` and `MUTAGEN_CONTROL_CONFIG_DIR` to pytest-owned temporary paths, verified a live daemon snapshot and path-free safe report, and requested daemon shutdown in teardown. This is an offscreen source integration check; it does not verify installed-GUI project actions, hook execution, or external SSH.
  The same pinned CLI passed `tests/test_mutagen_integration.py::test_frozen_real_mutagen_refresh_does_not_spawn_process_storm` 1/1 in 3.35s. Its unique data directory isolated the real daemon; the test suspended only that daemon, confirmed refresh responsiveness and no more than two concurrent CLI processes, then resumed and requested shutdown in teardown. This is offscreen source evidence, not installed-GUI or hook acceptance.
  On exact source candidate `b888cf232abcc99b42181caeca8396c72c3b4822`, Debian 13 / Python 3.12.16 Docker with network disconnected during tests, `test_mutagen_integration.py` passed 18 tests and skipped 11 (10 Windows NTFS cases; 1 manual-conflict gate); `integration/ssh/test_host_key_acceptance.py` passed 5 using disposable loopback OpenSSH keys.
  Linux Mutagen v0.18.1 archive SHA-256 `7735286c778cc438418209f24d03a64f3a0151c8065ef0fe079cfaf093af6f8f` matched the [WakeMeOps package lock](https://docs.wakemeops.com/packages/mutagen/). These fixture-local checks do not cover remote SSH topology, all supported operating systems/filesystems, installed-user hook consent, or daemon-wide conflict fencing.
  Exact candidate `b38286fdbdacaf88f6cf34fee7b5fb3274fbff1c` exercised MutaUI's real Mutagen 0.18.1 create and list paths in an isolated Linux Docker namespace with loopback OpenSSH and disposable pinned keys. Mutagen refused a wrong key, synchronized a marker, and forwarded a TCP echo. After the test SSH service and its connection processes stopped, the existing sessions transferred a new marker and forwarded again when the service returned. A cross-host topology, production trust rotation, and other operating systems remain open.
  Exact source candidate `1d01dd9a542226e04b3fa082f5f34b41492cc2e3` created real Mutagen 0.18.1 sync and TCP forwarding sessions between two Debian 13 containers on an internal Docker network. OpenSSH accepted the pinned host key and rejected a different key. Detaching the SSH peer put both sessions into reconnecting state, preserved their last healthy observation, and blocked auto-safe recovery while connecting. Session Doctor reported `ssh_disconnected`, `forward_destination_problem`, and `session_error`. Safe Diagnostics omitted all nine tested names, IDs, paths, and host/user strings. Reattaching the peer restored file transfer and forwarding on the original session IDs. This is a separate-peer Linux preflight using disposable data. Mixed operating systems, external network topologies, and an operator-sanitized incident remain open.
  Exact source candidate `407d447edd628ca21017231ec8b16405118061af` read one disposable UTF-8 conflict file over SFTP from Windows 11 / Paramiko 5.1.0 to Debian 13 / OpenSSH 10.0p2 in Docker. A loopback-only port mapping, explicit approval and a pinned ED25519 host key were used. The missing-consent, wrong-pin, oversized-file and symbolic-link cases were rejected. The copy matched SHA-256, closed cleanly, left the remote bytes intact and kept tested credentials, host, user, path and payload strings out of the audit.
  Windows 11 Pro build 26300 to Debian 13 in Docker, 2026-12-10: the portable build from `0bce851cbc6905f794129ba5ad4aeee8a333ce34` displayed real Mutagen 0.18.1 SSH sessions. Git for Windows OpenSSH used fixture-owned configuration and a pinned ED25519 host key. OpenSSH rejected a wrong pin. After interrupting the SSH service and its active connections, the original sync ID transferred a new file with matching SHA-256 and the original TCP forwarding ID carried an authenticated SSH request and response. The peer was mapped to Windows loopback. The source adapter at `c3b090c5757a729316ed2238ccfb8dcd42161cff` independently synchronized files in both directions and forwarded HTTP with the same platform pairing and a separate pinned Git for Windows OpenSSH fixture. All transfer checks completed before Windows fixture cleanup failed. External network topologies and trust rotation remain open.
  Exact candidate `ce9cfc43d4fbd34c69e802fc5ce092a255e6ef53` connected both TCP-to-Unix and Unix-to-TCP forwarding through real Mutagen 0.18.1 and pinned OpenSSH in a network-disconnected Debian 13 container. The remote Unix listener belonged to the SSH fixture account and had mode `0600`. Removing and restarting the destination socket preserved both original session IDs and restored the expected TCP response. The SSH peer used loopback within one container.
  On exact source candidate `81f21a5ba36dd780c09c6cff6b8da6e12750e88b`, Windows 11 Pro / NTFS with Python 3.13.2 passed all 10 `test_real_paused_session_survives_windows_journaled_install` crash/recovery cases using isolated temp roots and Mutagen v0.18.1. The Windows ZIP SHA-256 `76f8223d5e6b607efdd9516473669ae5492e4f142887352d59bc6934d1f07a2d` matched the previously pinned archive. This is a local filesystem fixture, not packaged-install, cross-client fence, or user-data acceptance.
- [ ] Validate 8/24/72-hour soak, memory/worker/window/FD leaks, retention/WAL recovery and missing samples on reference hardware. On exact candidate `dfc52eeb30bd0e0c5a79aa81bc2aec404e85db99`, Windows Python 3.12.10 passed 94 tests across `test_performance.py`, `test_performance_advisor.py`, `test_performance_tuning_dialog.py`, `test_audit_retention_boundaries.py`, `test_async_recorder.py`, and `test_worker_lifecycle.py` (2026-12-08). This is unit/lifecycle preflight only; it does not establish soak or reference-hardware behavior (see the [GUI acceptance ledger](audits/2026-12-04-gui-acceptance-ledger.md)).
- [ ] Compare Session Doctor output with an operator-sanitized real incident and complete external privacy acceptance. On exact candidate `dfc52eeb30bd0e0c5a79aa81bc2aec404e85db99`, Windows Python 3.12.10 passed 57 tests and skipped 2 across `test_snapshot_truthfulness.py`, `test_concurrency_and_conflict_safety.py`, and `test_insights.py` (2026-12-08). Synthetic sentinels verify missing or host/path-shaped clipboard metrics remain unknown; no real incident was read, so incident-grounded privacy completeness remains unverified. See the [GUI acceptance ledger](audits/2026-12-04-gui-acceptance-ledger.md#safe-clipboard-resource-metrics-2026-12-07).
  Exact candidate `33f36cd7b914030ec5f73752276c44bf3dbc0e5a` exercised three real Mutagen 0.18.1 safety halts over disposable Docker roots (emptied, deleted, type changed). Safe Diagnostics retained `root_problem` and three error states, omitted all 14 temporary path, name, and ID markers, and all six destination files survived. This controlled incident does not close the independent operator-sanitized comparison.
- [ ] Clean-installed user workflows and accessibility: keyboard-only, focus, assistive technology, themes, EN/CS and supported DPI on target native OS; independent native Windows demo evidence is not a packaged user acceptance.
  With a fixture that stalled session reads, the `534685a` AppImage and the `6ee8c0b` Windows onedir build took 24.19 and 24.00 seconds to exit and both launched two reads. The `0c16912` packages launched one read and exited in 0.27 seconds when extracted, 0.37 seconds through FUSE, 0.42 seconds as a Windows onedir and 0.92 seconds as a Windows single-file executable. The Windows tests sent a close event on a private desktop. The single-file test observed the exit of both processes and no surviving CLI read. The Windows startup-close case remains open for installed-user verification.
  Settings also apply the selected language to the standard Qt dialog buttons. The `6ee8c0b` AppImage on Ubuntu 24.04 WSL2/Xvfb switched the Mutagen CLI file picker from English to Czech in the same process, including **Cancel** and **Zrušit**. The `1573924` AppImage showed readable file lists and selection in dark and light themes, including the compact list. Esc closed the picker in both themes and no sync session was created.
  Exact candidate `9c554c5c2e65d6a99a3e4fd1d87a49fd42e7aae7` passed eight native Windows Qt checks for Alt+D from the Sync and Forwarding table or search field in both EN and CZ. Qt reported focus on the detail and exposed its localized text. The check used demo sessions and did not verify a Windows screen reader or a packaged installation.
  Windows 11 Pro build 26300, 2026-12-10: the PyInstaller portable folder built from `0bce851cbc6905f794129ba5ad4aeee8a333ce34` passed its packaged self-test with project-hook consent, the crash-recovery check for settings and SQLite history, and the PE version and CLI probes. The native window exposed the daemon status, sync table and a real local sync session through Windows UI Automation. A file transferred while the application was open matched SHA-256 across isolated endpoints using Mutagen 0.18.1. Ctrl+K and Enter opened a live SSH session, and Esc dismissed both the navigator and the exact-ID termination preview. The CLI confirmed that the session survived cancellation.
  Windows 11 Pro build 26300, 2026-12-10: Inno Setup 7.1.0 built the `8a5d40e7c1731aef73cc5f08e68d6c83e3339ee6` package with the Czech installer label fix. Clean 9.8.0 installation, upgrade from published 9.7.0, rollback after uninstall, and final uninstall passed in a disposable install directory and application profile. The checked phases preserved settings, SQLite history, and two saved connection profiles. The candidate matched the portable executable and passed PE version, CLI, project-hook, and license-file checks. The installer used a temporary per-user registration and Start menu shortcut, both removed at the end. One preliminary baseline self-test exited with `0xC0000005`; the baseline passed the repeat and rollback checks. Interactive setup and Narrator in the installed app remain open.
  Windows 11 Pro build 26300, 2026-12-10: the PyInstaller portable build from `b03b9f86f02b3a18c2a38c027cc54816cfb1d3f2` with the focus outline patch showed a visible outline after Alt+D on a real Sync session in English/light and a real Forwarding session in Czech/dark. Narrator's Speech Recap showed the full selected detail, including its name and status, in each case. The Windows UI Automation snapshot still showed the previous search focus during the keyboard move. The reading evidence comes from Narrator and the visual focus evidence comes from the actual desktop.
  The rebuilt portable executable with the Czech accessibility labels and live status translations passed its self-test (executable SHA-256 `c037c60f18724722db1d3accc65cde846a01b307dc80a6b309179477c0506f1c`). All 142 tracked application, dependency and packaging inputs matched the checkout. Narrator announced “Hledat stránky, relace a příkazy” in Quick Navigation and “Stav relace přesměrovává” after Alt+D. The detail outline remained visible. The test used the built-in Windows Narrator and an isolated Mutagen 0.18.1 daemon.

  Windows 11 Pro build 26300, 2026-12-10: candidate `8d136ecce606df041d682052321159f5530f8b8c` built with PyInstaller 6.22.3 and Inno Setup 7.1.0. The portable self-test and crash-recovery checks passed. In interactive Setup (SHA-256 `d67f9d5e0e72dfd265bba2dd4db21ea095c087d2d478b10187481753aa90e1e9`), Launch was unchecked and Finish did not start the app. A separate launch of the installed executable showed a live local sync in EN/CZ through Ctrl+K and Enter. The endpoints' test files matched SHA-256. A request to close during offline startup did not exit within 30 seconds. Closing from the idle desktop then exited, and the standard uninstaller removed the test installation and registration while preserving the isolated profile. Broader installed-user accessibility and platform coverage remain open.
  The installed `6618b0f` candidate on Windows followed Ctrl+K, Enter and Alt+D to a live forwarding detail in Czech/dark at Qt scale 1.5 and a live sync detail in English/light at scale 1.25. Both details scrolled into view and showed a visible focus outline. Windows UI Automation exposed the localized detail text, though the Czech focus snapshot still named the search field. The scale came from `QT_SCALE_FACTOR`. A clean installation of `9355271` at Qt scale 1.5 with isolated live sessions exposed Czech accessible names for all four Overview count buttons. The package self-test with project hooks and the final uninstall passed. The unsigned installer SHA-256 was `ec061c74521b673862f13b0774073dd3d39958114d4a90f730ba20aa9daab84a`. Narrator in the installed app remains open.
  The `9355271` Windows onedir and onefile packages passed the project-hook self-test and packaged settings and SQLite recovery after an interrupted transaction. The onedir application stayed running after Alt+F4 hid its window. The fixture synchronized a file while hidden. A secondary launch reopened the same process at the original session ID. After disabling minimize-on-close in the fixture profile, Alt+F4 exited the desktop process and SQLite `quick_check` passed. The onefile SHA-256 was `0a0fdcbb195947dbc014b831d7590ad9837a0ef1feeb8081d58f92deaa94492b`.
  The optional Windows Send To link from `9355271` appeared in the shell as `Mutagen Control.lnk` because its filename ended in `.lnk.lnk`. Inno Setup 7 compiled the corrected installer over the same application payload. An opt-in upgrade replaced the owned shortcut and the shell exposed `Mutagen Control`. Collision tests preserved an unrelated shortcut through install, upgrade and uninstall. The opt-out created no Send To shortcut, and the final uninstall removed the managed shortcut. The original shortcut's target and argument also opened the exact live session for a test directory with Czech characters and spaces when invoked with an isolated profile. Explorer context-menu activation with that isolated profile remains open.

  Exact candidate `8d136ecce606df041d682052321159f5530f8b8c` on Ubuntu 24.04 in Docker passed six tests in `integration/linux` and `integration/ssh` as a disposable non-root user. The root-account preflight rejected SSH public-key authentication. Successful coverage includes logind integration, pinned and changed host keys, reconnect and SFTP inspection. This used a fixture peer and does not establish a separate physical desktop or external network topology.

  The local Windows runner on `8d136ec` reported 4,021 passed, 86 skipped and three failures. Two project-watcher startup timing checks passed in a focused rerun on the same checkout. The session-summary separator was restored in the follow-up and verified with its regression test. A new complete run is required for the follow-up candidate.
- [x] Cross-check Basic/Advanced modes and documented sync/socket option families against Mutagen v0.18.1 source. Modes and per-endpoint CLI flags match; configuration docs correctly mark runtime capability as CLI/endpoint dependent. Sources: [sync create flags](https://github.com/mutagen-io/mutagen/blob/v0.18.1/cmd/mutagen/sync/create.go), [forward create flags](https://github.com/mutagen-io/mutagen/blob/v0.18.1/cmd/mutagen/forward/create.go).
- [x] Reviewed all eight current user-guide pages against the capability matrix and implementation inventory. Fixed active v9.6.0 references to v9.8.0 and corrected Czech macOS CI coverage in `23ba4a2` and `f148c2d`. Updated roadmap receipts to current master `dfc52eeb30bd0e0c5a79aa81bc2aec404e85db99`; `uv run --locked --no-sync python -m mkdocs build --strict` passed (2026-12-08). Native usability and accessibility remain separate open gates above.

### F10 acceptance recipe (candidate-bound)

Run fixture preflight on the exact candidate before native acceptance; fixture success alone does not close F10.

- **Conflict authority and recovery:** `tests/test_conflict_session_guard.py::test_guard_pauses_exact_session_before_operation`, `tests/test_manual_conflict_orchestration.py::test_candidate_rechecks_pause_and_observers_at_each_persistent_boundary`, plus platform fixtures `tests/test_conflict_recovery_windows.py::test_windows_journaled_install_survives_exit_after_original_move` and `tests/test_conflict_recovery_journal.py::test_journaled_install_survives_exit_after_original_move`. The manual-resolution UI, session-guard, orchestration, recovery-contract, conflict-inspector, and localized-preferences suites passed 132 cases on exact candidate `52cf20d371b2212263bca09460dca467d354c492` (2026-12-05). On `1a90c5a706a9430ef503a75441063db1e0e16842`, the production-off, explicit-disable and caller-override gate tests passed 3/3 (2026-12-05). The UI fixtures verify the disabled-write safety explanation in the conflict inspector. These inject races/failures into isolated files and journals; they do not prove a live daemon-wide fence.
- **Qt accessibility preflight:** with `QT_QPA_PLATFORM=offscreen`, `tests/test_ui_responsive.py` and `tests/test_monitoring_controller_failures.py` passed 68 cases on exact candidate `a5eb11a71f6e40823cc0c09bf9213dbd8573277d` (2026-12-05). This includes EN/CZ history-warning text, plain-text rendering, Tab focus policy, Qt accessible name, recovery clearing, and responsive-layout fixtures. `tests/test_mainwindow_flows.py::test_overview_history_warning_is_plain_keyboard_accessible_and_announced` passed 1 case on `d7c1ab70df09af3fb4aaa1b95ba53eb752b0947e` and again as the combined 69-case preflight on exact candidate `5d82beee39b93b4aeb5c53d6eb57a0d297cd22cb` (2026-12-05). Synthetic fixtures only: no SSH, hardware display, or screen-reader proof.
- **Native transaction, only after an all-client fence exists:** on each supported OS and filesystem, create disposable local/local roots and one divergent file; capture the exact session ID, endpoint pair, and conflict digest; review the winner and backup destination; race a second real Mutagen client attempting resume/flush/session change while the candidate pauses and reconciles; inject interruption at journal, backup, replacement, and recovery boundaries; restart and recover. Pass only if the other client cannot cross the fence, no competing target is overwritten, both valid copies and the journal survive uncertainty, and recovery applies only to the exact reviewed session/path. Record candidate SHA, OS/filesystem, Mutagen version, stages, results, and skips. If authority is unknown or the fence is unavailable, keep writes disabled.
- **Runtime and SSH:** use a disposable two-way-safe session and endpoint. `tests/test_mutagen_integration.py` covers real CLI with isolated local endpoints; `integration/ssh/test_host_key_acceptance.py` uses fixture loopback SSH. Neither establishes the operator-owned remote topology: test pinned-key success, wrong/changed-key rejection, interruption/reconnect, and a new marker transfer on each target OS without recording credentials.
- **Packaged desktop flow:** preflight with `tests/test_app_import.py::test_import_adds_source_package_path_when_missing`, `tests/test_ui_responsive.py::test_basic_navigation_keeps_only_the_current_advanced_route`, and `tests/test_onboarding.py::test_local_sync_smoke_refuses_incomplete_session_listing`; the full onboarding test module passed 24 cases on source candidate `de4d65a3c583647460db83e860481d025f30c158` (2026-12-05). The new regression proves an incomplete session listing cannot trigger session termination; the test still uses a synthetic client. Linux hooks with `tests/test_linux_file_manager_integration.py` passed 47 cases on candidate `cdac055b1ea5a67a90defbc4c6cf228446a9d127` (Windows temp-root fixtures only; not native Linux acceptance). macOS settings/plist with `tests/test_branch_maximizer_f3.py` and `tests/test_packaging_and_distribution_truthfulness.py`; Windows profile persistence with `tests/test_installer_profile_acceptance.py`. These use simulated/temp profiles or workflow fixtures. Native install, launch, close/reopen, upgrade, and uninstall still require disposable target-OS profiles and their real desktop integrations.

On exact master candidate `1bc5d59c64dcab70c8ac7f6222dfbcbe87996e64` (2026-12-05), `uv run pytest -q tests/test_installer_profile_acceptance.py tests/test_packaging_and_distribution_truthfulness.py` passed 14 cases. The profile migration/rollback fixture used pytest `tmp_path`; this is not an actual installer run.

- **Privacy and soak:** `tests/test_session_doctor.py`, `tests/test_insights.py`, and `tests/test_diagnostics_workflow.py` use synthetic evidence; the operator compares one real non-demo incident locally and supplies only candidate SHA, broad category, expected/observed code and severity, match result, and source class—no raw log, identity, path, host, or credential. `tests/test_monitoring.py::test_retention_and_query_bounding`, `tests/test_monitoring_reliability.py::test_retention_failure_does_not_count_committed_batch_as_failed`, and `tests/test_async_recorder.py::test_clear_event_batch_runs_prune_after_retention_interval` are lifecycle preflights; 8/24/72-hour leak/WAL/missing-sample acceptance still requires reference hardware and real elapsed time.

## Local candidate verification — 2026-12-10

Source commit `6618b0f08e5f4e88b4ce4878cd16b751e8014465` is on local `master`. The English and Czech UI changes cover sample sessions, action history, endpoint selection, unverified connections and the refresh footer after a daemon outage.

- Windows 11 Pro build 26300, Python 3.12.10, pinned Mutagen 0.18.1. The complete local runner passed 4,025 tests, validated 86 skips and reported branch coverage of 7,485/7,872 (95.08%). Static checks and four focused regressions from the master checkout passed.
- Windows portable folder and single-file builds passed packaged self-tests with the project-hook checks. The portable folder passed restart and SQLite recovery. Inno Setup 7.1.0 produced an unsigned local installer with SHA-256 `853c7c3526d11173f85c57923da0622e6846be0e2ed7b609774e8ed9baae21ce`. A silent run installed the local `8d136ec` baseline, upgraded to `6618b0f`, uninstalled it, rolled back to `8d136ec`, and uninstalled again. The package self-tests passed on each installed executable. The hashes confirmed the executable changed on upgrade and matched the original on rollback. Both uninstalls preserved the isolated profile, including the theme, two connection profiles, SQLite history and a fixture marker. The final per-user registration was removed. The interactive installer receipt above belongs to `8d136ec`.
- Ubuntu 24.04 Docker passed the Linux portable self-test, the installed DEB self-test and purge, and AppImage extraction under Xvfb as a disposable non-root user. AppImage SHA-256 `fce667fed1b9396b60b9fa24bed2faeca8d395dd938d1be39ee96cc28fc24675`. DEB SHA-256 `aab51ab8217139ca5a9435c169c33ce100d4cd4e5ff23d3477e70494347cff86`.
- The complete Ubuntu 24.04 Docker runner used Python 3.12.3 and pinned Mutagen 0.18.1. It passed 4,010 tests, validated 101 skips and reported branch coverage of 7,338/7,716 (95.10%). Six separate Linux and SSH integration tests passed under a disposable non-root account.
- The exact `f4bf533` checkout passed 4,011 tests and validated 101 skips on Ubuntu 24.04 Docker with Mutagen 0.18.1. Branch coverage was 7,339/7,716 (95.11%). Six additional Linux and SSH integration tests passed. The portable, installed DEB and extracted AppImage self-tests passed. The AppImage SHA-256 was `527c14faf0bb2c84c5e40cb508fdb550b91aebbfcbfba8f31980ee91890d9554`, and the DEB SHA-256 was `2b056c8ef6936e7b5e20168972d77dd63b0829790fff5121b1978017de06a065`.
- The exact `060ed11` Windows checkout passed 4,027 tests, validated 86 skips and reported branch coverage of 7,486/7,872 (95.10%). The pinned Inno Setup 6.3.3 compiler produced an installer with SHA-256 `b94a83edfc6a2af7711936397a37b5c806ae925d12144a9591fa3296741d7415`. A silent Czech install of the published v9.7.0 baseline upgraded to this candidate and migrated the Send To shortcut. Both package self-tests passed. The rollback restored the published executable after the candidate was uninstalled. Both uninstalls preserved the isolated settings, connection profiles, SQLite history and fixture marker.
- The installed `060ed11` Windows build previewed a native project without running its hook or creating a session. The `1f90341` AppImage kept the Start button disabled until the separate shell consent was checked. The `a36fb77` AppImage then verified the updated Czech confirmation on Ubuntu 24.04 WSL2/Xvfb with Mutagen 0.18.1. **Zrušit** left the hook and sync unstarted. With the exact confirmation text, the hook ran once, the project sync transferred the fixture file, and the audit recorded verified completion. The dialog displayed **Stav projektu byl ověřen** and omitted the unrelated forward. The unrelated forward stayed unchanged.
- At `1f90341`, the full local Windows runner passed 4,027 tests, validated 86 skips and measured branch coverage of 7,487/7,872 (95.11%). The portable folder and single-file builds passed packaged self-tests and recovered settings and populated SQLite history after interruption. Pinned Inno Setup 6.3.3 built the unsigned installer (SHA-256 `3f28432835e4001763a5636383716da0f0cff110d9246f8f226aac0edda47edf`).
- At `1f90341`, the full Ubuntu 24.04 Docker runner passed 4,012 tests, validated 101 skips and measured branch coverage of 7,340/7,716 (95.13%). Six additional Linux and SSH integration tests passed. The installed DEB and extracted AppImage passed self-tests under a disposable account.
- At `a36fb77`, the full Windows runner passed 4,028 tests, validated 86 skips and measured branch coverage of 7,487/7,872 (95.11%). Both Windows portable packages passed the project-hook self-test and recovered settings and populated SQLite history after interruption. Pinned Inno Setup 6.3.3 built the unsigned installer (SHA-256 `dbab585c218a0a3a2d8fc9a0d695bc5683812985deeb981f3653f2d8d1041f39`). The installed Ubuntu DEB and extracted AppImage passed package self-tests under a disposable account. The AppImage used for the Czech confirmation had SHA-256 `400c4277609a0d78b3ec4000a0e1025bbaef203e6d9dfcb4ca4b67c4382af5f7`.
- On Ubuntu 24.04 in Docker, `a36fb77` passed 4,013 tests with 101 validated skips and branch coverage of 7,339/7,716 (95.11%). Six separate Linux and SSH integration tests passed.
- The full local Windows runner passed 4,029 tests on `6ee8c0b` and 4,031 on `1573924`, with 86 validated skips on each revision. Ubuntu 24.04 Docker passed 4,014 and 4,016 tests respectively, with 101 validated skips and six separate Linux and SSH integration tests on each revision.
- Linux packaging pins the type 2 AppImage runtime to release `20251108` and verifies its SHA-256. A network-disabled preflight repacked the `1573924` payload with the verified runtime. The exact `534685a` build then verified both downloads and built the DEB and AppImage. The installed DEB test and purge, extracted AppImage test and mounted FUSE test in Ubuntu 24.04 WSL2 passed. The AppImage SHA-256 was `3a523062f83adcc57a8a9d10ae9ccc4fed2e6ba039c0fa6396debaf49cacb083`.
- On `0c16912`, the full suites found one failure on each platform in a standalone snapshot host without a window cancellation signal. The controller now accepts a host without that optional signal. The six separate Linux and SSH integration tests passed on `0c16912`. Pinned Inno Setup 6.3.3 built the Windows installer with SHA-256 `2cfe4b88262cb43ec1591bd38e1f489088e13dee31c4251fa5fe1a7e56ecf98c`.
- The `6eaf577` checkout retained the `6618b0f` product code and exercised a real SSH host-key rotation from Windows 11 Pro to Ubuntu 24.04 in Docker. Mutagen 0.18.1 used Git for Windows OpenSSH and an isolated known-hosts file. With the old ED25519 key pinned, MutaUI's connection probe rejected the replacement key, the pin stayed unchanged, and sync and HTTP forwarding stopped. After the new key was pinned from the fixture's public key, the original session IDs transferred a matching file and forwarded HTTP again. Session Doctor reported `ssh_host_key_changed` with the related sync and forwarding errors. Safe Diagnostics retained the error states and omitted all nine tested identity and path markers. The fixture daemon stopped, its files unlocked, and the container was removed. External SSH topologies and incident-based privacy acceptance remain open.
- Ubuntu 24.04 and Fedora 45 under WSLg passed the AppImage self-test with FUSE and in extraction mode. The packaged integration command installed and removed the Nautilus launcher and Dolphin service entry while preserving an unrelated marker in Docker. On Ubuntu 24.04 WSL2 with Xvfb, the real context menus in Dolphin 23.08.5 and Nautilus 46.4 passed the selected directory verbatim to the exact AppImage in extraction mode. With an isolated Mutagen 0.18.1 daemon, both menus opened the live session for that directory. A second Nautilus request switched from an unrelated session back to the original session ID within the existing MutaUI process. The original session transferred a new marker afterward and the unrelated destination was untouched. The managed entries were removed after testing. A separate clean profile without Mutagen on PATH correctly reported an unavailable session list. Physical Linux desktop acceptance remains open.
- Windows synthetic offscreen table benchmark on a Ryzen 7 7800X3D, five repetitions. Median Qt view filter/render time was 33 ms for 1,000 sessions and 168 ms for 5,000. Incremental refresh produced zero model resets at both sizes. Reference desktop measurements remain open.
- The Windows offscreen soak uses an isolated Mutagen 0.18.1 daemon and a live local sync fixture. The short preflight for `6618b0f` exited cleanly and SQLite quick-check passed. The Czech-profile run for `0c16912`, started on 2026-12-10 at 21:51 UTC, was interrupted by a host reboot after about 1,380 seconds. No completion checkpoint or final SQLite integrity receipt exists; this is not a passing soak and must be rerun against the current candidate.
- On exact Windows `master` candidate `7ded4067365a6fffa889f8d65447b84c4cb78c68`, Python 3.12.10 passed 55 focused UI/localization tests on 2026-12-11: `test_ui_preferences.py`, `test_endpoint_chooser_ui.py`, `test_session_dialog_localization.py`, and `test_project_dialog_localization.py`. This covers Czech catalog entries and endpoint identity/tooltip labels; it is a focused preflight, not full-suite, native assistive-technology, installed-package, or platform-matrix acceptance.
- On exact Windows `master` candidate `e9051353662c5c27b609355ba7c23a14da6f0c38`, Python 3.12.10 and pinned Mutagen 0.18.1 passed `test_mutagen_integration.py` and `test_packaged_project_hook_acceptance.py`: 31 passed, 1 skipped (2026-12-11). The same modules passed 31/1 with Mutagen 0.18.0 on exact docs-only successor `813aea69b045d6af8742c473cd89714eaae3d7cb`; source code is identical. Both live-daemon runs use isolated temporary data and verify project-hook refusal without shell consent, then hook execution, sync and termination with consent. The sole skip is the manual conflict write test, intentionally disabled. Remote SSH/host-key, installed-package consent UX, cross-process conflict fencing, and native desktop acceptance remain open.

- Exact-current-candidate follow-up on Windows `master` HEAD `6ad49ecc700828317d3611b95ed7b180c2b05e75`, Python 3.12.10: `tests/test_mutagen_integration.py` plus `tests/test_packaged_project_hook_acceptance.py` passed 31 tests with 1 intentional skip on both upstream checksum-verified stable CLIs. Mutagen 0.18.1 binary SHA-256 `D9829413DFD47304DED128FB6696C92E9726C0DAFD95C46F1909443EE17299FF` passed in 26.84s; Mutagen 0.18.0 binary SHA-256 `A072B9C8C1E2827CCE13B8E1E6B5A88151C809AA4A7350DA66222B46DFC90590` passed in 29.23s. The live integration uses a unique temporary daemon data directory and disposable project; without shell consent the hook marker stays absent, then explicit consent runs the hook, syncs the fixture and verifies termination. The skip remains the disabled manual conflict write. This closes the isolated Windows daemon/hook compatibility check for both stable versions; it does not prove installed GUI consent, remote SSH/SFTP faults, native platform UX or cross-client fencing. The existing installed 9.8.0 process tree remained active and untouched.
- On exact local Windows `master` candidate `55f45eb2004a7cca75c292c6c3f967e4d7b488df`, Python 3.12.10 with pinned Mutagen 0.18.1 passed the full runner: 4,042 passed, 86 skipped, branch coverage 7,505/7,892 (95.10%). The isolated `test_project_recovery_async.py` module passed 48/48 after increasing two worker-start waits from 3 to 10 seconds; the full run then passed. `scripts/ci/run_static_checks.py` also passed all checks. One `runpy` warning remains in `test_gui_capture.py`. The runner receipt marks the working tree dirty only because the active Hub plan JSON is modified; no source or test files are dirty. This is local Windows evidence, not hosted CI or native install acceptance.
- On exact local Windows `master` candidate `3c747ca7c4a3131413fa51de2085608607f3e145`, Python 3.12.10 with pinned Mutagen 0.18.1 again passed the full runner: 4,042 passed, 86 skipped, branch coverage 7,505/7,892 (95.10%), with no pytest warnings. `test_gui_capture.py` now invokes the real `python -m scripts.gui_capture --help` entry point in a child process, avoiding a test-induced `runpy` warning. `scripts/ci/run_static_checks.py` passed all checks. The receipt marks the tree dirty only for the active Hub plan JSON; no source or test paths are dirty. This remains local Windows evidence, not hosted CI or native install acceptance.
- At this earlier acceptance checkpoint, the recorded interactive Windows install receipt used SHA-256 `423303c6377b719b7ecd07aacaf7b98b10fd1c184e24ceebcd58533e4860bc3`, while the then-current approval named a different SHA prefix/suffix (`D67F9D5E` / `A90E1E9`). That receipt was not accepted for the mismatched candidate. The operator later approved and installed the exact setup hash recorded in the later Windows section; this does not retroactively validate the earlier receipt. Static Inno Setup source marks the post-install Launch item unchecked; silent CI does not test the interactive Finish choice or uninstall while the app is running. Preserve any installer residue until its ownership and role are verified; do not remove it manually.
- On exact local `master` candidate `e1b1b70440f0f1ae4c0f6690f775cdb79dddb7f1`, Ubuntu 24.04.5 Docker with Python 3.12.3 passed the full runner: 4,027 passed, 101 skipped, branch coverage 7,358/7,736 (95.11%). The separate `integration/linux` and `integration/ssh` suites passed 6/6 as a disposable non-root user. An initial root-context run failed 4 SSH assertions because the fixture derives `User root` while `PermitRootLogin no`; this was an execution-context mismatch, not a passing run. The same candidate built and passed AppImage and DEB checks: AppImage extraction self-test; DEB install, self-test and purge; isolated profile marker retained. SHA-256: AppImage `ab431c61bbcbd9d5dbe06f60578b0e9435f3dc78c8d003c59d72e13c3677b557`; DEB `3bca376bfc3fb38c257cd116c3109812b71a38470b9e3c56005e85f854d48e8e`. The exact AppImage also passed `--self-test` under Fedora 45 WSLg in extraction mode with the same verified hash. Docker and WSL do not establish native desktop, file-manager, clean-user upgrade or physical target-distro acceptance; those gates remain open.

Native Mac hardware and an operator-sanitized real incident were unavailable for this checkpoint. The macOS desktop walkthrough and incident-based privacy acceptance remain open.

## Local candidate verification — 2026-12-11

The entries in this section are timestamped checkpoints, not current live status. The later
`Windows soak and native UI review (2026-12-11)` section records the final soak outcome and
subsequent approval and installation of the exact setup candidate.

On local `master` HEAD `24e5935f2c323fd551042c51a3bca6dde109bf2d`, Python 3.12.10 and PyInstaller 6.22.3 built the Windows one-directory package from the same product and packaging files as tested candidate `3c747ca7c4a3131413fa51de2085608607f3e145`. The packaged executable passed `scripts/run_self_test.py --require-project-hooks` with clean shutdown and the Windows PE/version verifier reported `9.8.0`. Executable SHA-256: `be96bb6facef3b1bb9f9a1fd2cbd930dd81c1066ead6398f2e0f80318ac56344`. The hook check is the packaged non-executing self-test; live Mutagen hook behavior is separately covered by the unchanged source and the 31-pass/1-skip live-daemon tests recorded above.

At this portable-package checkpoint, Inno Setup had not yet been installed and no setup had been built or launched. The only approval then available named hash prefix/suffix `D67F9D5E` / `A90E1E9`; it did not authorize the later setup candidate. The operator subsequently approved and installed the exact candidate; see the later Windows section.

The offscreen eight-hour soak for product-source candidate `3c747ca7c4a3131413fa51de2085608607f3e145` started at `2026-12-11T02:48:34Z` with an isolated Windows profile and Mutagen 0.18.1. The 20-minute checkpoint passed, including convergence of a new marker from alpha to beta and a live `Watching for changes` session. It was active at that checkpoint; it did not complete, as the later outcome records. Its local log is `test-results/soak-3c747ca/soak.jsonl`.

At `2026-12-11T03:28:55Z`, the same soak passed its 40-minute checkpoint: `soak-marker-002.txt` converged to beta, the exact Mutagen session remained `Watching for changes`, and app PID 38532 was alive. The final eight-hour receipt is still pending.

At `2026-12-11T03:49:06Z`, the same soak passed its 60-minute checkpoint: `soak-marker-003.txt` converged to beta, the exact Mutagen session remained `Watching for changes`, and app PID 38532 was alive. The final eight-hour receipt is still pending. On exact local `master` HEAD `687e202`, the EN/CZ endpoint chooser regressions passed 3/3; source and package inputs are unchanged from tested product candidate `3c747ca`.

At `2026-12-11T04:09:17Z`, the same soak passed its 80-minute checkpoint: `soak-marker-004.txt` converged to beta, the exact Mutagen session remained `Watching for changes`, and app PID 38532 was alive. The final eight-hour receipt is still pending.

At `2026-12-11T04:29:22Z`, the same soak passed its 100-minute checkpoint: `soak-marker-005.txt` converged, the exact Mutagen session remained `Watching for changes`, and app PID 38532 was alive. The final eight-hour receipt is still pending.

At `2026-12-11T04:49:33Z`, the same soak passed its 120-minute checkpoint: `soak-marker-006.txt` converged, the exact Mutagen session remained `Watching for changes`, and app PID 38532 was alive. The final eight-hour receipt is still pending.

On exact local `master` HEAD `18be1a9`, `integration/ssh` passed 5/5 in 2.04s on Ubuntu 24.04 / Python 3.12.3 / OpenSSH 9.6p1 with dependencies from `uv.lock`. The non-root disposable container mounted source read-only and had its network disconnected before the tests. One pytest cache warning resulted from the read-only checkout. This verifies loopback host-key rejection/change, recovery after a server flap, and SFTP inspection/audit fixture behavior; it does not verify external SSH endpoints or the cross-platform network matrix. Product, SSH integration and locked dependency inputs match `3c747ca`.

Inno Setup 6.3.3 was installed in portable mode under ignored `dist/`; it created no uninstaller or Add/Remove Programs entry. Its immutable release asset matched SHA-256 `0bcb2a409dea17e305a27a6b09555cabe600e984f88570ab72575cd7e93c95e6`, and Authenticode status was `Valid` for `Open Source Developer, Martijn Laan`. The existing `dist-fast/MutagenControl` held an older build, so it was preserved. A local copy of the checked-in installer script changed only input/output paths to use the verified one-directory package above. Inno Setup 6.3.3 compiled it successfully as ignored `dist/MutagenControl-9.8.0-windows-x64-setup.exe`: 35,093,148 bytes, SHA-256 `ba1c0fcd63b84db968bd67df6b24173498d75deeb134c64bda8fe699b1a273bc`, unsigned. The embedded executable has the separately verified SHA-256 `be96bb6facef3b1bb9f9a1fd2cbd930dd81c1066ead6398f2e0f80318ac56344`. The package source was built at `90d27c5`; current `342dfaa` adds roadmap evidence only, with no changes to product, tests, package script, CI, version, or lockfile. At this checkpoint no setup had been launched; the operator later approved this exact hash and the install result is recorded in the later Windows section.

Static security scan on the local tree completed across 353 files and skipped 113. It reported zero release-blocking findings and one medium `exec` pattern marked test-only at `tests/test_coverage_evidence.py:133`. Review: the test builds `sample.py` from a fixed literal inside its pytest-owned `tmp_path`, then executes it only under Coverage to collect fixture branch arcs; no user input or external source reaches this call. Classified as intentional test-harness behavior, not a product vulnerability; the heuristic still reports it. This scan does not replace incident-based privacy review, which remains open without a sanitized incident.

Current-source follow-up on local `master` HEAD `ee2e6eb29059e0889ad2bed9d2624b2c77cbd4d4`: the indexed security audit completed across 354 files and skipped 113. It found the same single medium, test-only `exec` at `tests/test_coverage_evidence.py:133`, with zero high-severity and zero release-blocking findings. Manual review confirmed `coverage_project` writes the fixed fixture source under pytest `tmp_path`, then the test executes only that fixture to collect Coverage arcs; this is not a product execution path. The heuristic remains visible; sanitized-incident privacy review remains open.

Static review of remote inspection for source candidate `3c747ca` confirms the adapter loads the explicit `known_hosts`, rejects unknown keys, uses only the selected private key, and disables agent and implicit-key discovery. The audit stores host/target hashes plus size and content hashes, not raw credentials. This is code-level evidence only; incident-based privacy and external SSH topology acceptance remain open.

## Accessible session empty-state updates — 2026-12-11

On local `master` HEAD `d1310da6df73b65f6a9c9336c60d8bec5a8ec96f`, `tests/test_empty_state_truthfulness.py` passed 8/8 in 4.80s. Its Qt accessibility-event regression verifies that the English and Czech unavailable-state heading is announced once when the session page is visible, is not announced while another page is open, and has an accessible Name matching the visible heading. A repeated refresh does not duplicate the event. This is offscreen Qt API evidence; native screen-reader announcement behavior and visual desktop acceptance remain open.

## Disposable Mutagen and SSH recovery — 2026-12-11

On exact local `master` HEAD `d1310da6df73b65f6a9c9336c60d8bec5a8ec96f`, the disposable Linux acceptance container passed against Mutagen 0.18.1. Image: `mutaui-local-acceptance:verified-1f90341` (`sha256:6f44dff13272500447eefbc540f3793f12b4f39302f2fcbbc7118eef07760e87`). The run used `--network none`, 512 MiB memory, one CPU, no published ports, a generated SSH host/client key pair, strict pinned `known_hosts`, and a non-root disposable SSH peer. No host Mutagen profile or user data was used.

The `two-way-safe` session `sync_ieTcscU1URp9aIhhtxt1PICfwV8YsqaQwm9XdjR7QTx` converged in both directions: initial SHA-256 `89f01525fdc4adaecf9b5ff42d1be8d2d98b8021e13f4d7f2bc9371f1392a514` and peer-created SHA-256 `378ef5e0e71356664eb955c345755bb76568470024278ed0ac72b1d34f92db14`. Loopback forwarding `fwrd_NU7FJpSd3AbJ51cIWQmtfUA1Tvtg30gYkWyAvnWg8HU` returned the expected request/response. After stopping and restarting the SSH server, the queued file converged with SHA-256 `db0d91ac1bbee7f95271a3d93cde78afe910488346f16c27eb50309ef74182f4`; sync and forwarding recovered with the same IDs. The runner terminated both sessions and the daemon; container exit was 0.

Reproduction script and complete console log are ignored local artifacts at `test-results/mutagen-live-ssh-e2e-20261211/run-attempt12.sh` and `run-attempt12.log`. This closes only the disposable local CLI sync/forward/recovery slice. It does not prove the installed GUI consent or project-hook lifecycle, external SSH/SFTP behavior, cross-platform networking, package acceptance, or native desktop UX. Those remain open.

On exact local `master` HEAD `c0d7f0a`, Windows CPython 3.12.10 passed 102/102 focused project-hook and safety tests in 13.75s: `tests/test_native_project_dialog.py`, `tests/test_packaged_project_hook_acceptance.py`, and `tests/test_project_failure_boundaries.py`. These cover preview/consent reset, refusal, forged plans, replacement races, and the packaged non-executing hook self-test. They are source tests; installed GUI consent and a real installed hook lifecycle remain unverified.

On exact local `master` HEAD `87911ac`, `tests/test_mutagen_integration.py::test_native_project_start_and_terminate_against_isolated_mutagen` passed 1/1 in 1.05s on Windows CPython 3.12.10, using pinned Mutagen 0.18.1 (executable SHA-256 `D9829413DFD47304DED128FB6696C92E9726C0DAFD95C46F1909443EE17299FF`). A disposable local project refused to run its hook without shell consent; explicit consent created the marker, the local sync converged, and terminate completed. The fixture uses a unique temporary daemon profile and endpoints. This proves current-source CLI integration only; installed GUI consent remains unverified.

## Current release baseline

MutaUI v9.8.0 was published on 2026-12-03 from commit `97257f0a006da6d51db4d468fb35ac791e6e1810`. [Release workflow run 47202634119](https://github.com/Harfusha/MutaUI/actions/runs/47202634119) passed source security, all four build/test targets, canonical coverage aggregation, and publication. This closes the hosted release gates for that SHA; the native/manual validation areas below remain separate.

The source-equivalence check at local `master` HEAD `1f60fa27e480ee818e490613dfb0b2ff15c085cf` confirmed that source candidate `3c747ca7c4a3131413fa51de2085608607f3e145` is an ancestor and the tree diff contains only `AGENTS.md` and this roadmap. Subsequent local commits here are documentation-only. Product source, tests, CI workflows, packaging inputs, and dependencies remain unchanged, so the recorded candidate-bound local test receipts apply to the current product/test tree. This does not provide hosted exact-head CI or native platform acceptance; `origin/master` remains `697e22829be3f7786c98224e1a85087613987a1d` under the local-only workflow.

## Source checkpoint `14718ff` — 2026-12-10

At the 2026-12-10 checkpoint, the latest-release API returned v9.8.0. Source
checkpoint `14718ff` was 277 commits beyond its tag by local `git rev-list`;
the exact compare API was last checked at parent `2dd88b4`. [Checks run
48540005547](https://github.com/Harfusha/MutaUI/actions/runs/48540005547) passed
all six jobs on parent SHA
`2dd88b4004e24efbacba811802b0bfa0a18400e3`. Commit `14718ff` changes only the
Windows postinstall launch default and has local targeted test evidence; it
has no hosted CI. A local v9.8.0 candidate was built with CI-pinned Inno Setup
6.3.3: SHA-256
`841a2dae5cfff341cf56758e0bfc47745a9bdb926dcfa9096031c59a4aea87bc`.
Packaged version, clean shutdown, and crash-recovery checks passed. Interactive
installation/navigation/uninstall remain pending exact-candidate approval.
Later source checkpoints are recorded separately; this evidence remains bound
to its exact candidate and does not alter the published v9.8.0 release.

Current acceptance blockers and owners stay in Hub plan `plan_3633c4195d5e`. Manual conflict writes remain disabled pending a daemon-wide fence and crash recovery. Native installed-user platform acceptance, independent incident privacy review, reference-hardware performance, and soak remain open.

An earlier read-only check on 2026-12-11 found none of the previously observed
installed-app PIDs (32684, 13504, 27368) running. At that check, unrelated
Klinika services and `immich_ml` were active and free physical memory was
1.37 GiB. No MutaUI test, build, container, or soak was started at that time.
This did not close the native UI, live-hook, or soak gates.

At 2026-12-11 18:54 UTC, a new read-only check found 2.93 GiB free and multiple
unrelated Docker workloads including `immich_ml`; no MutaUI containers were
present. Focused offscreen host tests passed, but no Docker package validation
or soak was started. Keep resource-heavy acceptance paused until unrelated
workloads clear and the operator confirms a safe memory window.

## Local UI polish — 2026-12-10

On the local `master` checkout based on `6fe2890`, the endpoint chooser now
omits the short session ID for unique names and extends it only as far as
needed to distinguish duplicate names. Exact `(kind, session ID)` item data
and the full ID in tooltip/search data remain unchanged. The English/Czech
forwarding tooltip labels and status are covered by the new
`tests/test_endpoint_chooser_ui.py` regression cases.

The focused command passed 59 tests:

```sh
uv run --locked python -m pytest -q tests/test_endpoint_chooser_ui.py \
  tests/test_server_monitoring_ui_localization.py tests/test_ui_preferences.py
```

Ruff lint and format checks passed for the changed source and test. The real
offline-demo capture script rendered all 11 pages in both
languages at 1280×800; the Czech run also rendered session states. The
endpoint comparison page was visually reviewed in EN and CZ with no horizontal
overflow. Generated captures are ignored under `ui-preview/` and are not
release or native accessibility evidence. These checks do not close the
assistive-technology, installed-user, live Mutagen/SSH, privacy-incident,
reference-hardware, or soak gates.

On exact current `master` HEAD `73f396b554cc6414c44a2d34a7d9add346a77536`,
`src/` and `tests/` are unchanged from product-source candidate
`6ad49ecc700828317d3611b95ed7b180c2b05e75`. Python 3.12.10 reran
`tests/test_endpoint_chooser_ui.py` and `tests/test_empty_state_truthfulness.py`:
11 passed in 4.32s. This rechecks endpoint identity/tooltips and empty-state
announcement coverage with Qt offscreen; it is not native screen-reader evidence.

A full Windows runner attempt on `79b183f` stopped at an unbounded nested Qt
event loop in the session-table benchmark tests. Those tests now post an
unrelated deferred-delete directly, then verify the benchmark leaves it
pending and clean it up explicitly. The exact surrounding 220-test session/UI
segment passed after this correction; the complete runner still needs a fresh
candidate-bound pass.

## Historical master and candidate evidence through 2026-12-08

Checks #348 / run 48010790229 on exact master `22440c3f7a8bd1994c3be1ae49918c99cff0115f` failed at `Scan tracked files for new secrets` (exit 123). Its report has not received an authorized redacted review, so exact-head security acceptance remains unresolved. The code candidate remains `dfc52eeb30bd0e0c5a79aa81bc2aec404e85db99`; 22440c3 is documentation-only. Published v9.8.0 remains the release; no newer release was created. These hosted results do not close native desktop, privacy-approved incident, live SSH, assistive-technology, reference-hardware, or soak gates.

Follow-up Checks #349 / run 48027824548 on exact master `c8a60a68a66d83a112cec827024489b612931a52` failed at the same secret scan (job 147344856747, exit 123). A local scan of that exact checkout found no new secret values; exit 3 came from a stale location for one already reviewed test-fixture finding (`tests/test_mainwindow_flows.py`, `Secret Keyword`, `is_secret=false`), moved from line 6834 to 6860 with the same hashed finding and review flags. The baseline location is corrected in this checkpoint; exact-head hosted revalidation remains pending. The canonical four-target coverage job succeeded (job 147355959073), but its per-platform report contents remain unreviewed. The four performance artifacts come from the synthetic offscreen benchmark in `benchmarks/session_table_benchmark.py`, which records latency without regression thresholds and explicitly does not represent installed-GUI or live-Mutagen performance; they do not close reference-hardware acceptance. No source candidate or release changed.

Post-release cross-platform [Checks #293](https://github.com/Harfusha/MutaUI/actions/runs/47674038364) passed on exact candidate `c2f135965985bb6ba21205cd02c6a05bb7bda215` (2026-12-06), including Windows, Ubuntu 24.04, macOS 15 ARM and Intel, security, static checks, and canonical four-target coverage. Historical Windows checkpoint `78d9138ca00a3fb5734790007a552983d41a730d` passed 3,932 tests with 86 platform/safety skips and 95.20% Windows branch coverage; it is not current cross-platform evidence. No new release was created; see the [GUI acceptance ledger](audits/2026-12-04-gui-acceptance-ledger.md) for exact evidence limits.

Before this documentation checkpoint, `master` and `origin/master` were `0fec5a95e8c029a07ea271f29deaf4fd727a1c6f` (2026-12-07). The application code/test candidate `ce58fe4fa788aab59a36d45a11b36aeb721bac84` passed all six jobs in [Checks #47887780728](https://github.com/Harfusha/MutaUI/actions/runs/47887780728): Ubuntu, Windows, macOS 15 Intel and Apple Silicon, workflow/dependency/YAML/secret checks, and canonical four-target coverage. Documentation-only follow-up [Checks #47892856308](https://github.com/Harfusha/MutaUI/actions/runs/47892856308) on `0fec5a9` ended after 23m52 because GitHub could not acquire the macOS ARM runner; canonical coverage then lacked that runner's aggregate report. This is an infrastructure failure, not a code assertion failure; the complete passing code/test receipt remains bound to `ce58fe4`. No duplicate run was started.

On the earlier `0fec5a9` checkpoint, focused Windows tests passed: `test_settings_import_sync.py` (2), `test_events_and_recovery_truthfulness.py` plus `test_project_recovery_async.py` (77), `test_insights.py` with synthetic privacy sentinels (18), `test_forward_configuration.py` plus `test_forward_configuration_replacement.py` (27), `test_endpoint_adoption_boundaries.py` plus `test_session_provenance.py` (66), and `test_reconfiguration.py` (23). These are 213 focused fixture tests, not a full-suite or native-platform acceptance. No real incident/log was read. The published unsigned v9.8.0 tag remains unchanged; source changes since it are a separate master candidate.

### Checkpoint and candidate history through 2026-12-08

The published unsigned [v9.8.0 release](https://github.com/Harfusha/MutaUI/releases/tag/v9.8.0) remains tag `97257f0a006da6d51db4d468fb35ac791e6e1810` (2026-12-03); `pyproject.toml` still declares `9.8.0`. At the completed #351 CI checkpoint, `master`/`origin/master` was `4e56c9ca3dd528edb16f1fab9218510e96aaff1b`, 174 commits after that tag. This checkpoint validates a distinct master candidate; the published tag and assets were not changed.

Exact-master Checks [#350](https://github.com/Harfusha/MutaUI/actions/runs/48039164493) are terminal: Ubuntu 24.04 and macOS 15 Intel passed; Windows failed during rollback to the genuine v9.7.0 installer because its self-test exited `3221225477` after UI/profile/history probes; macOS 15 ARM was cancelled after hosted-runner acquisition failures; canonical four-target coverage failed because the ARM report was absent. Dependency/workflow/YAML/secret checks passed. The previous #349 Windows pass on `c8a60a6` does not override this exact-master rollback failure. The legacy self-test teardown race is a source-supported hypothesis, not a confirmed cause. Follow-up [Checks #351](https://github.com/Harfusha/MutaUI/actions/runs/48045638003) on exact head `4e56c9ca3dd528edb16f1fab9218510e96aaff1b` completed successfully: Windows, Ubuntu 24.04, macOS 15 ARM, macOS 15 Intel, workflow/dependency/YAML/secret checks, and canonical four-target coverage. The Windows genuine-v9.7.0 baseline install, candidate upgrade/self-test, uninstall, and rollback/self-test all passed; the #350 access-violation failure did not reproduce. Coverage artifact `mutaui-canonical-coverage-attempt-1` binds to this SHA: 23,860/24,324 lines (98.09%) and 7,465/7,786 branches (95.88%); both 95% gates passed with zero added native exclusions in the canonical aggregate. This is master-candidate evidence; the published v9.8.0 release/tag remains unchanged. Hosted checks do not close native desktop, privacy-approved incident, live Mutagen/SSH, accessibility, reference-hardware performance, or soak gates. Do not republish v9.8.0 from master without those gates.

Earlier guide reconciliation in `23ba4a2` and `f148c2d` updated active installation/platform pages to v9.8.0 and aligned Czech macOS PR-runner text with `.github/workflows/ci.yml`. Historical v9.6.0 evidence remains explicitly version-pinned.

Post-release master follow-up: code candidate `66be79676e5a506bda612a808e30f130f9e628ae` corrects demo-mode labels that could imply a live daemon; its focused Qt smoke test passed (1 test), targeted Ruff passed, and a live demo accessibility-tree check showed the simulated-state labels. Checks run [#356](https://github.com/Harfusha/MutaUI/actions/runs/48157088040) on `7f89a5848ebaa6e4a6d4e82eaf8976ce2adf5766` failed at `ruff format --check` because `tests/test_gui_smoke.py` needed formatting; test and later workflow steps were skipped. Commit `29daede0a0cf133fa99d7b20cbc7914814ec4e52` fixed formatting, but exact-head Checks run [#360](https://github.com/Harfusha/MutaUI/actions/runs/48158700739) then failed on Ubuntu, Windows and macOS with the same two tests: a language-switch test still expected live daemon copy in demo mode, and three demo literals were missing Czech catalog entries. Commit `f1fa045ee80a8df1864cb5c1f0d2cb40ea837681` updates those assertions and moves the CZ strings into the catalog. On that candidate, 5 targeted GUI/localization tests passed; Ruff format/check and lint passed. Candidate `bf608445bedf3d6c3b6e0350862aa993e3fb07fe` also adds explicit EN/CZ demo-copy cases (3 smoke tests passed) and passed 174 POSIX fixture tests with 25 skips on Ubuntu 24.04 WSL2/Python 3.12.3, `/tmp` ext4. The full suite was not run locally. These source checkpoints do not alter the published v9.8.0 tag or assets, and they do not close native screen-reader, runtime, privacy-incident, manual-conflict, reference-hardware, or soak gates.

Exact-head Checks run [#361](https://github.com/Harfusha/MutaUI/actions/runs/48164417630) on `f4e3b818a37d092683f6cd2458607c15326e8795` passed Ubuntu, Windows, macOS Apple Silicon, macOS Intel, and canonical four-target coverage. The dependency/workflow/YAML/secret job failed because the scanner wanted to move the existing synthetic `Secret Keyword` baseline entry after a three-line test expansion; changed-file dry-run found no added or removed secret identities. Candidate `d6acfed608ea49440ec3f3eccbb97d8a1597ea1a` preserves that fixture line; the scanner dry-run and `test_secret_baseline_consistency.py` pass locally without changing `.secrets.baseline`. Its hosted checks were completed on descendant candidate `6438aa3d4a15bdf4fd96d40c1cef0bd1942f25cf` in run #363 below.

Exact-head Checks run [#362](https://github.com/Harfusha/MutaUI/actions/runs/48168789647) on `a8099229e05eb5f0d855713596efef629b20be3e` passed Ubuntu, Windows, macOS Apple Silicon, and dependency/workflow/YAML/secret checks. The macOS Intel job was cancelled at its 30-minute workflow timeout after 3,868 tests passed and 154 skipped (96.75% reported platform coverage); it did not upload its native evidence bundle. Canonical four-target coverage therefore failed because the Intel bundle was missing; this run is not a full exact-head CI pass. The matrix job timeout was raised to 45 minutes in `6438aa3d4a15bdf4fd96d40c1cef0bd1942f25cf`. Exact-head Checks [#363](https://github.com/Harfusha/MutaUI/actions/runs/48175615257) on that commit completed successfully across Windows, Ubuntu, macOS ARM, macOS Intel, dependency/workflow/YAML/secret checks, and canonical four-target coverage. Canonical artifact `mutaui-canonical-coverage-attempt-1` is bound to this run (SHA-256 `4d1e33f305af5e13afa20cd871e5840a73f715283b884ffce37cf5c561fc5a5d`). This establishes hosted CI for the source candidate, not native desktop, privacy incident, live daemon/SSH, accessibility, manual conflict-write, reference-hardware, or soak acceptance.

## Local master UX follow-up (2026-12-10)

Background snapshot refresh failures now keep their full diagnostic in the log and show a short, localized, non-modal footer message. They no longer open a critical dialog from a polling callback, where its nested Qt event loop could dispatch another failing poll recursively. User-triggered command errors remain modal.

The canonical local Windows runner passed on the working tree at `master` HEAD `15c13f8`: 4042 passed, 86 platform skips, zero failures, and branch coverage 7505/7892 (95.10%). The ignored `test-results/evidence.json` records this local observation. It is not native CI certification. Pytest reported one existing `RuntimeWarning` from `scripts.gui_capture` being imported before its `runpy` execution.

## Windows soak and native UI review (2026-12-11)

The interrupted offscreen soak ran on exact product candidate
`3c747ca7c4a3131413fa51de2085608607f3e145`. At 2026-12-11 05:09:44 UTC it
reached 141.0 minutes: marker `soak-marker-007.txt` converged, Mutagen remained
`Watching for changes`, stderr stayed at 305 bytes, and app PID 38532 was alive.
Its target was 2026-12-11 10:48:34 UTC; it did not reach that target.

At 2026-12-11 05:29:54 UTC the same run reached 161.2 minutes. Marker
`soak-marker-008.txt` converged; Mutagen remained `Watching for changes`, stderr
stayed at 305 bytes, and app PID 38532 was alive at that checkpoint.

At 2026-12-11 05:50:05 UTC it reached 181.3 minutes. Marker
`soak-marker-009.txt` converged; Mutagen remained `Watching for changes`, stderr
stayed at 305 bytes, and app PID 38532 was alive.

At 2026-12-11 06:10:16 UTC it reached 201.5 minutes. Marker
`soak-marker-010.txt` converged; Mutagen remained `Watching for changes`, stderr
stayed at 305 bytes, and app PID 38532 was alive at that checkpoint.

At 2026-12-11 06:30:27 UTC it reached 221.7 minutes. Marker
`soak-marker-011.txt` converged; Mutagen remained `Watching for changes`, stderr
stayed at 305 bytes, and app PID 38532 was alive at that checkpoint.

At 2026-12-11 06:50:33 UTC it reached 241.9 minutes. Marker
`soak-marker-012.txt` converged; Mutagen remained `Watching for changes`, stderr
stayed at 305 bytes, and app PID 38532 was alive at that checkpoint.

At 07:37 UTC the original command session was unavailable, PID 38532 was absent,
and the log contained no later event or completion receipt. Windows System
events Kernel-Power 41 at 06:55:37 UTC and EventLog 6008 report an unexpected
restart after the last checkpoint. System event 1001 reports bugcheck
`0x000000d1` and a minidump; the responsible component has not been identified. The
eight-hour gate is unverified; preserve the isolated artifacts for inspection.
On 2026-12-12, a read-only follow-up confirmed `121126-24000-01.dmp` exists.
The current Windows account received `Access is denied` when opening it.
Analyze the dump with an authorized Windows debugger before a fresh soak.

A read-only follow-up on December 12 matched SHA-256 for the seed and all
12 logged markers across both endpoints. A temporary copy of the database,
WAL and shared-memory files passed SQLite `integrity_check`. The 7,256
persisted samples span 02:45:40 to 06:55:13 UTC, with a maximum adjacent
sample gap of 8.326 seconds. The final sample preceded the kernel boot by
about 22 seconds. The original source database and sidecar hashes stayed
identical. The test log ends at 241.9 minutes without a completion receipt.

System record 245119 (`nvlddmkm`, event 153) occurred at 06:52:47 UTC,
before kernel boot at 06:55:35 UTC and WER record 245228 (bugcheck `0xD1`).
The event sequence does not identify the faulting driver. The minidump is
still inaccessible under the current account. The same follow-up ran the
monitoring, recorder and instance lifecycle suite on `70995f1` (88 passed,
one skip). Receipts are under ignored `test-results/soak-recovery-audit-3c747ca/`.
The history receipt SHA-256 is
`bc2026a04e4cdbeebb0ce5921798b7c0c674539b923b08570d9cf5926976e565`.

Windows Computer Use inventory at 05:00 UTC found no MutaUI window; the only
matching window was `consent.exe`, titled `Inno Setup is requesting your
permission`. No UI action was taken at that point. The operator subsequently
approved setup SHA-256
`ba1c0fcd63b84db968bd67df6b24173498d75deeb134c64bda8fe699b1a273bc`.
On 2026-12-11, its per-user silent installation succeeded without a restart,
created the HKCU uninstall entry, and the installed executable SHA-256 was
`be96bb6facef3b1bb9f9a1fd2cbd930dd81c1066ead6398f2e0f80318ac56344`.
The installed self-test reported rendered UI pages and server groups and
exercised project-hook denial, stale-target rejection and consent using a fake,
non-executing CLI. A live installed-user hook remains unverified. Logs are retained under ignored
`test-results/package-24e5935/`. Native visible UI, keyboard, uninstall,
upgrade, and assistive-technology acceptance remain open.

Read-only inspection of the installed 9.8.0 app on 2026-12-11 found its
first-run Welcome wizard and Native Mutagen Project Inspector open for the
disposable project (SHA-256
`94ece3ebade34e897b8de89dc41a4b6998ae5e07aea79f5eb374d6a662b51fc3`). The
window belonged to PID 32684, whose executable version and SHA-256 matched the
installed 9.8.0 binary (`BE96BB6FACEF3B1BB9F9A1FD2CBD930DD81C1066EAD6398F2E0F80318AC56344`).
The selected CLI reports Mutagen 0.18.1, SHA-256
`D9829413DFD47304DED128FB6696C92E9726C0DAFD95C46F1909443EE17299FF`. This
matches the `mutagen.exe` entry in the preserved Windows archive with SHA-256
`76f8223d5e6b607efdd9516473669ae5492e4f142887352d59bc6934d1f07a2d`, recorded
as the previously pinned 0.18.1 archive above. The CLI pin is verified; profile
isolation and daemon availability are not. The sidebar reported the Mutagen
daemon unavailable after a CLI connection timeout.
The acceptance directory's top level contained only `mutagen.yml` (118 bytes).
The expected `hook-marker.txt` was absent from the project root and both
`alpha`/`beta` fixture directories; no action receipt existed. No project action
or hook ran, and isolation of this app's configuration profile was not
established. Live installed-user hook acceptance remains blocked pending a
separate disposable profile and available pinned CLI/daemon.

An installed Windows demo launch used an isolated configuration and Mutagen
data directory. The native overview rendered and its Windows accessibility tree
exposed the demo label, simulated-data explanation, navigation and session
table. One Tab observation reported the main window as focused; this is not a
complete keyboard or screen-reader assessment. The preview process exited
after Alt+F4. No live sessions were used for this observation.

A second isolated installed demo preview showed a visible Tab transition from
`New sync` to `New forward`. The Computer Use accessibility observation still
reported the main window as focused for both observations, so the focused
element needs verification with an actual screen reader. Alt+F4 exited the
preview process. This partial check does not close keyboard or screen-reader
acceptance.

Offscreen accessibility check: the session empty-state heading's accessible
name matches its visible text. When a visible heading changes, the controller
sends one polite `QAccessibleAnnouncementEvent`; hidden views and unchanged
text send none. `tests/test_empty_state_truthfulness.py` passes 8/8 on the pinned
PySide6 6.8.3 runtime. This proves Qt event and interface behavior only;
native screen-reader delivery and keyboard focus remain unverified.

On local `master` HEAD `c44c04a`, the pinned Mutagen 0.18.1 CLI passed two
isolated real-daemon integration checks: `test_real_mutagen_safe_report_export_uses_isolated_cli_snapshot`
(1/1 in 1.28s) and `test_frozen_real_mutagen_refresh_does_not_spawn_process_storm`
(1/1 in 3.35s). Both used a temporary Mutagen data directory; the safe-report
case also isolated the Control config, verified a live daemon snapshot and
checked that the CLI path and data-directory path were absent from the export.
The refresh case checked responsiveness while its fixture daemon was suspended,
bounded matching CLI concurrency to two, then resumed and requested daemon stop
during cleanup. These offscreen source-integration results do not prove the
installed GUI's profile isolation, live project-hook consent flow, SSH/network
acceptance, or native desktop behavior.

## Current product boundaries

Linux Dolphin folder actions now include the Czech label `Otevřít složku v MutaUI`; the default English label remains `Open folder in MutaUI`. A focused regression checks the generated service entry. Native menu discovery remains part of Linux desktop acceptance.

On 2026-12-11, local EN/CZ copy polish covered project import and references,
baseline and YAML save states, project apply confirmation, SSH key selection
and read-only remote-inspection consent, and the cached CLI tooltip. The
offscreen focused suite passed 142 tests on the working tree based on master
`6e6ad9e98db2255ddb21ac40adaff97b417f9966`. This fixture evidence does not
establish live SSH behavior or physical screen-reader acceptance; the
announcement regression checks the emitted Qt accessibility event only.

On local `master` source checkpoint `ee66ddcbfa44eb925f540069af2d3f36a797e6ca`,
the combined offscreen command for `tests/test_empty_state_truthfulness.py` and
`tests/test_mainwindow_flows.py::test_apply_ui_language_updates_dynamic_widget_text_and_accessibility`
passed 9 tests in 3.49s. `tests/test_endpoint_chooser_ui.py` passed 3 tests in
0.78s. These checks cover current-candidate language updates, empty-state
accessibility events, and endpoint chooser behavior; they do not prove native
screen-reader delivery or keyboard-focus behavior.

On the working tree based on `62615fa` with a test-only addition,
`tests/test_ui_formatting.py` passed 7 tests in 0.66s. The new Czech connection
detail regression confirms localized labels while preserving dynamic counts and
data values. Ruff check and format passed; production source was unchanged.

On exact master HEAD `461391faacbdfff96414168a8ccb82df6ea82460`, four focused
conflict-write guard tests passed in 0.86s. They verify the production flag is
false, callers cannot override it, the dialog hides/disables the action and
never calls its handler, and a rejected write leaves both files, audit and
backups untouched without digest or flush calls. This proves fail-closed
behavior only; it does not prove a safe writer or justify enabling manual
conflict writes.

On exact master HEAD `835e968ff177fc302541b87501d50d5fb4e38c39`, six focused
forward-configuration/replacement, event-history truthfulness, and session
alert/recovery test modules passed 128 tests in 3.42s. These fixture-backed
checks cover preserved shared socket options, clear-result truthfulness, and
incident recovery state; they do not prove live SSH/SFTP or cross-platform
network behavior.

On exact master HEAD `c92af5dc313ac4dccd774b705abff41099538607`,
`tests/test_settings_import_sync.py`, `tests/test_reconfiguration.py`, and four
session-preflight fingerprint tests passed 29 tests in 0.95s. These fixture
checks cover imported alert/favorite state, replacement guards, and exclusion
of volatile telemetry from configuration identity; they do not establish live
native-session behavior.

On exact master HEAD `1b6a55e1e4df212b259b1e19f644440d646f228d`,
`tests/test_packaging_linux.py` passed 14 tests, the native-library/GLIBC and
distribution truthfulness module passed 13, and the PowerShell crash-recovery
fail-fast test passed 1. `scripts/ci/run_static_checks.py` also passed on this
Windows host, including Ruff, mypy, generated-reference, Markdown, strict
MkDocs and source verification. These results do not prove native Linux
installation or hosted exact-head CI.

On exact master HEAD `8434c3b156b01cb437389618fae2bba18e48abe9`, endpoint
adoption/session creation and structured identity fixtures passed 64 tests in
5.40s. CI runner skip-policy, release-separation and secret-baseline suites
passed 51 tests in 2.40s. These are Windows-host fixture checks; hosted
exact-head CI and native endpoint acceptance remain open.

On the same product-source checkpoint, `tests/test_mutagen_integration.py::test_real_mutagen_safe_report_export_uses_isolated_cli_snapshot` passed 1/1 in 1.82s using the pinned Mutagen 0.18.1 Windows CLI. The official archive SHA-256 was `76f8223d5e6b607efdd9516473669ae5492e4f142887352d59bc6934d1f07a2d`; executable SHA-256 was `D9829413DFD47304DED128FB6696C92E9726C0DAFD95C46F1909443EE17299FF`. The test used its temporary Mutagen data directory and temporary Control config. This verifies a local isolated daemon snapshot/export path only; it does not prove SSH/SFTP, project-hook execution, installed-user GUI consent or normal-profile isolation.

The same pinned CLI also passed `tests/test_mutagen_integration.py::test_frozen_real_mutagen_refresh_does_not_spawn_process_storm` (1/1 in 3.97s). Its test-owned daemon is identified by exact executable and temporary data directory; cleanup resumes it if suspended and requests daemon stop. This verifies bounded local refresh responsiveness and CLI concurrency only, not remote SSH/SFTP or installed-user behavior.

`tests/test_mutagen_integration.py::test_native_project_start_and_terminate_against_isolated_mutagen` passed 1/1 in 0.95s on the same source checkpoint and pinned CLI. The isolated test rejects project start without shell consent, then runs a temporary hook after consent, verifies the sync post-check and terminates the project. This is source-level local-daemon evidence; installed GUI consent, the user's normal profile and remote SSH/SFTP remain unverified.

Manual conflict writes remain disabled on all platforms until concurrent replacement is proven safe. Remote inspection stays read-only and conflict recommendations are advisory. Linux daemon registration is managed outside MutaUI, and no Finder/Services integration is shipped. See [capabilities](capability-matrix.md) before planning new support.

Distribution is unsigned; signing and notarization are not current release prerequisites. Release checks and package formats are defined by the current workflow and [release guide](developer/build-and-release.md). Creating documentation or a PR does not request a new release.

## Planning policy and history

The [historical archive](history.md) retains prior reports and specifications. The earlier [PR-001–041 roadmap](https://github.com/Harfusha/MutaUI/blob/1dd72baff4d80a7a7205d5be80b6ed96cc7bbfc8/docs/roadmap.md) remains available in Git history. Record current criteria here and keep execution status in Hub plan `plan_3633c4195d5e`. Reconcile historical results with the exact current candidate before treating them as acceptance.

On 2026-12-11, both clean UI worktrees at `6618b0f` were removed after
confirming that commit is an ancestor of `master`. Their test, UI and package
evidence was copied into ignored `test-results/preserved-*` directories and
the copied files' SHA-256 values matched. Both branches and the two historical
stashes remain. These copies are historical evidence, not current acceptance.

## Current Session Doctor privacy checkpoint (2026-12-11)

On exact local `master` HEAD `04cfb2b350f2e1bbc3d8ee0e00db45bc9f613830`,
endpoint chooser, empty-state/accessibility, and UI-formatting tests passed 18
tests in 3.43s. On its source parent `524c13e93e8f9a13422a29949677e33c6c2410bc`,
`tests/test_troubleshooter_dialog.py` passed 30 tests in 0.67s and Ruff check
passed; `tests/test_session_doctor.py` passed 22 tests in 0.25s. EN/CZ refusal
coverage verifies that declining diagnostic sharing leaves the clipboard
untouched and does not open the save dialog. Session Doctor reports still carry
raw technical details; copy and export retain them only after explicit user
consent. The [privacy guide](privacy.md) now names Session Doctor reports under
raw diagnostics requiring confirmation. This fixture-backed check does not
verify sanitization against a real incident. A real sanitized incident remains
required.

Read-only host check at 2026-12-11 19:27 UTC found `immich_ml` healthy and
2.57 GiB free RAM; no MutaUI container was running. No Docker acceptance run or
soak was started because unrelated workloads remain active and no safe-window
confirmation was received.

On local `master` HEAD `7fbc93d115b60585ce22f057e0e3f7a97515de08`, the
Session Doctor copy confirmation now names endpoint paths and hosts in both EN
and CZ, matching the export warning. The regression test failed before this
change and now passes with `tests/test_troubleshooter_dialog.py` (30 passed in
1.14s). The complete static-check runner passed, including Ruff, format, mypy,
settings reference, Markdown, strict MkDocs and source verification. Native
demo accessibility was inspected, but monitor capture failed; no visual
screenshot acceptance is claimed. The isolated demo process has exited.

On exact local `master` HEAD `35092df035d11f4dd9efdbc3c770bfaff7256a22`,
`tests/test_empty_state_truthfulness.py` passed 8/8 in 3.62s. Its accessibility
event check confirms that a visible session page announces the changed heading
once with polite priority, the heading's accessible name matches its visible
text, and a hidden page emits no announcement. This intercepts Qt accessibility
events offscreen; physical screen-reader and native desktop acceptance remain
open.

On exact local `master` HEAD `6af10fa`, `tests/test_session_doctor.py` and
`tests/test_troubleshooter_dialog.py` passed together: 52/52 in 0.75s. This
confirms the consent and copy-warning regressions with the current source; it
does not replace comparison against a real sanitized incident.

On exact local `master` HEAD `2983a8f`, the production manual-write gate and its
Windows CI skip contract passed 2/2 focused tests. The direct write API refuses
while the gate is false, before digest/flush callbacks, file replacement, or
audit creation. This preserves the fail-closed boundary; it is not evidence to
enable writes or a substitute for daemon-wide fencing and recovery proof.

On exact local `master` HEAD `ea7f96c`, `tests/test_conflict_inspector_dialog.py`
passed 41/41. With the production gate off, the manual-resolution control is
hidden and disabled, its details explain the inspected-file and recovery risks,
and invoking the handler does not call the supplied resolver. This verifies
the UI gate, not cross-client exclusion or safe recovery.

On exact local `master` HEAD `3f844a4`,
`tests/test_manual_conflict_orchestration.py` passed 30/30 in 2.05s. These are
source-level orchestration checks; daemon-wide exclusion and recovery remain
unproven.

On exact local `master` HEAD `97c1c7a93711ad7604d784c73c895322159f9558`,
Windows Python 3.12.10 ran the endpoint chooser language regression,
`tests/test_session_doctor.py`, `tests/test_troubleshooter_dialog.py`, and
`tests/test_empty_state_truthfulness.py`: 61 passed in 4.49s. This confirms the
localized chooser/tooltip, diagnostic consent copy and Qt announcement
regressions on Windows; it does not prove native screen-reader delivery or
replace physical UX acceptance.

On the same source, `scripts/ci/run_static_checks.py` passed: Ruff, formatting
(440 files), mypy (141 source files), settings-reference consistency, Markdown,
strict MkDocs, source verification, and static Qt layout checks. MkDocs emitted
its upstream end-of-life notice; the strict documentation build succeeded.

### Packaged Session Doctor privacy and clipboard language (2026-12-12)

The exact `46b2dad` AppImage ran with a disposable Mutagen 0.18.1 daemon
in offline Ubuntu 24.04 Docker/Xvfb. Moving a synchronized fixture root
aside produced the native `halted-on-root-deletion` state. The Czech UI
reported a root problem, and the raw clipboard prompt named paths, hosts and
technical details with No focused. Declining kept the test clipboard bytes
unchanged. The separate safe clipboard summary and JSON export omitted the
fixture identifiers, names, paths and CLI version. The safe JSON retained
`root_problem` and current observation state. The container exited 0 without
OOM. Captures and receipts are under ignored
`test-results/mutaui-doctor-privacy-46b2dad/`. Manifest SHA-256:
`7d63c06b98c0dbf1e191d5caf69c6f792f908cb766cd3448d46117f27658ec66`.

The packaged Czech button produced an English clipboard summary. The fix
uses the active UI language for its headings, status, resource and privacy
labels. It retains the allowlisted inputs and JSON format. A targeted
regression failed on the old Czech headline and passed with the fix. The
diagnostic, privacy and troubleshooter suites passed 91 tests with two skips.

Ubuntu Docker built and self-tested AppImage and DEB at exact source
`ee8d1f51bcf3132677221aa00d43bbad9e3d1d10`. The disposable DEB profile
survived installation and purge. AppImage SHA-256:
`6cc323453bf2d753a04ef19e6e2b85231a1193c6f994cd001d5348377b9abc3f`.
DEB SHA-256: `a68b0e2e9bf3e44285a465bf0af2fb2a7454bab1ae7711261a496d75ed32043c`.
Two offline AppImage GUI cases with the native root-deletion halt copied
the new safe summary in Czech and English respectively. Each left the
clipboard unchanged when raw copy was declined. The safe clipboard and JSON
omitted all eleven tested fixture values. The JSON retained `root_problem`
and the active session counts. Both containers exited 0 without OOM.
The paired evidence is under ignored `test-results/mutaui-doctor-privacy-ee8d1f5/`.
Manifest SHA-256: `fe407033f39b599c81d370f1a5860c25c35d3686218f1b7a56d943dcd988fd14`.
The operator-sanitized real incident remains unavailable.

### Packaged SSH key rotation and recovery (2026-12-12)

The exact `ee8d1f5` AppImage ran with Mutagen 0.18.1 and a separate OpenSSH
peer on a private internal Docker network without published ports. Initially
two-way-safe sync and TCP forwarding passed using the pinned fixture host
key. Detaching the peer moved both native sessions to connecting states and
the packaged Diagnostics page showed findings for both sessions.

After the peer returned with a new key, OpenSSH and SFTP rejected it. The
original `known_hosts` hash stayed unchanged and a queued marker did not reach
the peer. The package's safe JSON reported `ssh_host_key_changed` and omitted
eleven tested fixture identifiers, paths and trust details. Mutagen forwarding
recorded the specific key rejection. Sync still reported its earlier poll
error during the connecting state.

After explicitly pinning the new key from the fixture's public key, both
original native sessions recovered. A flush requested while sync was still
connecting failed. Once both sessions reported healthy states, the same
sessions transferred SHA-256-matching markers in both directions and carried
the expected TCP response. A read-only SFTP download matched the recovered
marker. After refresh, Diagnostics showed no findings. Both containers exited
0 without OOM. Captures and receipts are under ignored
`test-results/mutaui-packaged-ssh-ee8d1f5/`. Manifest SHA-256:
`20c2aabb75b9689520837b7c59182d935bc9e9ea6dd7e971cf87376935b7c7ee`.
Operator-owned remote topologies and cross-platform latency remain open.

## Linux Docker follow-up (2026-12-11)

On exact local `master` HEAD `97c1c7a93711ad7604d784c73c895322159f9558`, an
offline Ubuntu 24.04 container used a clean `git archive` source tree, pinned
Mutagen 0.18.1, and a read-only repository mount. The full runner did not produce
a complete JUnit or coverage receipt: with a 1 GiB cap it stalled at 86% after
more than 10 minutes and was stopped; with a 2 GiB cap it passed 86%, reached
95%, emitted one failure marker without a final test identity or traceback,
then stalled while using nearly 2 GiB. Host memory fell below the safe budget
for another increase, so that disposable container was stopped too.
The 2 GiB run had no `--init`; earlier Linux evidence on an older candidate
showed two child-process tests passing when rerun with `--init`. This is a
plausible unverified cause, not an explanation for the current failure marker.
Partial logs and collection diagnostics remain under ignored
`test-results/linux-docker-97c1c7a-clean-20261211/` and
`test-results/linux-docker-97c1c7a-2g-20261211/`. These are incomplete attempts,
not Linux passes. Resume only with a safe host memory window and verbose/timeout
diagnostics. Native Linux desktop, package install/uninstall, file-manager,
upgrade/data-retention and accessibility acceptance remain open.

## Czech tooltip catalog follow-up (2026-12-11)

On the local `master` source based on HEAD `97c1c7a`, the focused catalog test found `Cached CLI version` translated in the generic text catalog but absent from the tooltip catalog. Added the matching tooltip entry, `Verze CLI z mezipaměti`. The locked Windows run `uv run --locked --no-sync pytest -q -p no:cacheprovider tests/test_ui_preferences.py tests/test_gui_capture.py` passed **35/35**. This is focused local UI/catalog evidence; the exact candidate has no hosted CI run.

After the tooltip fix was committed as `2947cd4`, the same focused tests were
rerun on exact local `master` HEAD `327194d`: 35 passed in 3.27s.

## Current Linux integration checkpoint (2026-12-11)

On exact local `master` HEAD `c220d83766070b7c8ca92f607bea3c5ea0b5deb9`,
the Ubuntu 24.04 integration step `python -m pytest -q -p no:cacheprovider
integration/linux integration/ssh --tb=short` passed **6/6 in 2.63s** with
Python 3.12.3, PySide6 6.8.3, and pinned Mutagen 0.18.1. The source archive
was mounted read-only; the test ran as non-root `mutaui-check` with Docker
`--init`, a 1 GiB memory/swap cap, two CPUs, no network, and isolated HOME,
Mutagen data, and control-config paths. Tests used generated disposable SSH
keys, loopback OpenSSH, and a private D-Bus session. JUnit and command output
are preserved in ignored
`test-results/linux-integration-c220d83-20261211/`.

This closes only the current-source Linux SSH fixture and D-Bus integration
step. It does not close the full test runner, native Linux desktop or package
install/uninstall, file-manager integration, physical accessibility, or
release acceptance. The full runner remains deferred until at least 3.2 GiB
free host RAM; native distro/package and file-manager checks still need their
target environments.

On the same exact `c220d83766070b7c8ca92f607bea3c5ea0b5deb9` Windows source,
the focused endpoint chooser, empty-state accessibility announcement,
Session Doctor, and troubleshooter regression set passed **63/63 in 3.61s**
with `uv run --locked --no-sync pytest -q -p no:cacheprovider` and the four
corresponding test modules. This verifies the current Qt event/name and
diagnostic-consent regressions at source level; physical screen-reader delivery
and real-incident sanitization remain unverified.

## Manual conflict-write gate checkpoint (2026-12-11)

On exact local `master` HEAD `2b5c8cba7bab27414f67c2ebec1fbe1d8e01aed7`,
`uv run --locked --no-sync pytest -q -p no:cacheprovider
tests/test_manual_conflict_orchestration.py tests/test_conflict_inspector_dialog.py`
passed **71/71 in 2.25s**. This confirms the current source still refuses the
manual-write path while the production gate is disabled. It does not prove
daemon-wide non-revocable fencing or safe recovery; manual conflict writes
remain disabled pending those demonstrations.

On the same exact current `master` HEAD, `uv run --locked --no-sync pytest -q
-p no:cacheprovider tests/test_logging_controller.py
tests/test_history_schema_boundaries.py` passed **12/12 in 1.72s**. These tests
verify Czech display translation for a recognized app-owned event while the
stored event and exported file retain their original text, and verify
unsupported/malformed history schemas fail without rewriting existing data.
This does not substitute for the missing real sanitized Session Doctor incident
comparison.

## Repository acceptance crosswalk follow-up (2026-12-11)

On exact local `master` HEAD `2b5c8cba7bab27414f67c2ebec1fbe1d8e01aed7`,
`uv run --locked --no-sync pytest -q -p no:cacheprovider
tests/test_events_and_recovery_truthfulness.py
tests/test_forward_configuration_replacement.py tests/test_settings_import_sync.py
tests/test_project_recovery_async.py tests/test_project_receipt_boundaries.py`
passed **107/107 in 27.01s**. This adds current-source regression evidence for
the corresponding crosswalk items; it does not close live external-process,
installed-user, privacy-incident, or cross-platform acceptance.

Linux full-run readiness remains below its existing resource gate. The host
reported 3.85 GiB free before read-only Docker preflight; subsequent checks
ranged from 1.31 to 2.99 GiB, with the latest at 1.56 GiB and unrelated Docker
workloads active. The pinned image contains Python 3.12.3,
`uv`, and Mutagen under `/tmp/mutaui-ci/mutagen-test-cli/mutagen`; no full
runner was started while memory was below 3.2 GiB.

## Historical Linux full-run failure triage (2026-12-11)

The preserved 2 GiB run log contains one `F` at progress marker 3928 of 4105.
The matching exact-candidate collection list maps that ordinal to
`tests/test_ui_preferences.py::test_literal_ui_text_calls_have_czech_catalog_entries`.
That run used source before `2947cd4`; that later commit added the missing
`Cached CLI version` tooltip translation. On current local `master` HEAD
`15b2280`, the mapped test passed **1/1 in 2.32s** in Ubuntu 24.04 with Python
3.12.3 and PySide6 6.8.3, a read-only source mount, no network, and a 512 MiB
container cap. The complete `tests/test_ui_preferences.py` module then passed
**29/29 in 2.16s** under the same constraints. This identifies a likely cause
for the historical `F`; the old run remains incomplete and the current full
Linux runner still needs a fresh candidate-bound pass with `--init` when RAM
is safely above its existing gate.

## Installed project-hook GUI follow-up (2026-12-12)

The installed 9.8.0 executable (`BE96BB6FACEF3B1BB9F9A1FD2CBD930DD81C1066EAD6398F2E0F80318AC56344`)
opened a disposable project in a distinct test config and Mutagen data
directory under ignored `test-results/installed-hook-live-53bc002f5923495496d02e2a9b3f2df2/`.
The Native Mutagen Project Inspector showed one sync declaration, both hook
commands, and that hooks are displayed but never executed during inspection.
The project SHA-256 was
`d0af8b4c5027bb3944e3d8a692eb81c82855529e0a9df2ece106ab36b027cb00`.

The isolated app reported the Mutagen daemon unavailable. Computer Use could
read the exact window's accessibility tree, but clicking the project-action
preview failed with `coordinate input geometry is unavailable`. No preview,
consent, start or terminate action ran; both hook marker files remained absent
and the isolated app process was stopped. This confirms read-only project
inspection in a separated profile only. Installed GUI hook execution and
consent remain unverified; resume when the isolated daemon is available and
native UI input can target the app window.

A separate Windows preflight verified the pinned Mutagen 0.18.1 executable
with SHA-256 `D9829413DFD47304DED128FB6696C92E9726C0DAFD95C46F1909443EE17299FF`.
Run `mutagen daemon run` as a supervised process with a disposable absolute
`MUTAGEN_DATA_DIRECTORY`. Wait for both read-only JSON list requests to return
`[]` before launching the installed app with that same data directory and a
separate `MUTAGEN_CONTROL_CONFIG_DIR`. The preflight returned `[]` for sync and
forwarding and both `daemon stop` and the daemon process exited with status 0.
Evidence is under ignored `test-results/mutagen-foreground-21df74b3847a/`.
The installed app and its hook actions were not run during this preflight.

A later native attempt used the same installed EXE and pinned CLI with new
disposable directories under `test-results/installed-hook-foreground-b4c49ab49bbd/`.
The inspector showed its exact fixture, one sync declaration, two hooks and
`Daemon online`. The accessibility click intended for Project actions opened
the adjacent YAML editor instead. Escape closed the editor. The project
file's SHA-256 remained `9ba8043b8aae6703da86e7933a616a4cf6ad22c364514211df7d647274d85b2d`.
No project preview or hook execution was observed. At the end of the run the
isolated sync and forwarding stores contained no session files, the test app
process was gone and the daemon exited with status 0. The installed GUI
connection to the isolated daemon is verified; project-action acceptance
remains open.

A separate installed 9.8.0 run opened **Project actions…** from the inspector
with the foreground daemon online. The native preview showed `project list`,
the fixture's exact file and SHA-256, and the declared `acceptance` sync. The
disposable daemon exited with status 0, both session lists remained empty and
the YAML hash stayed unchanged. The run did not exercise Start, Terminate or
shell consent. Local cleanup evidence is under ignored
`test-results/installed-hook-keyboard-dfb99f81eb26/`.

The source change following that run gives all eight project actions readable
English and Czech labels. Preview, consent and execution use the action ID
stored in the combo box item. The EN/CZ regression checks the exact `list`,
`start` and named `run` arguments and verifies that shell consent still gates
execution. The six project and localization test modules passed 180 tests. The
final localization rerun passed 9 tests. Ruff and strict MkDocs passed.
Actual Qt screenshots at 700×515 in both languages are under ignored
`test-results/project-action-copy-20261212/`. These captures use the source
dialog with disposable data and do not establish installed acceptance.

A follow-up moved the action risk, exact target and shell commands above the
declared sessions and CLI details. The Czech preview now translates the risk
description for each project action and the inactive project state. The
project-dialog and authority suite passed 78 tests, followed by 39 tests in the
final localization and catalog check. In four 700×515 Qt captures (EN/CZ ×
Start/named command), the command was in the initial viewport, and Execute
remained disabled without consent. Captures are under ignored
`test-results/project-action-review-20261212/`. Installed hook execution
remains open.

### Live packaged project actions on Ubuntu Docker (2026-12-12)

The AppImage from `f48b5ef9bb9a4010ab0e936845eb20a831cd22f5` ran with the
pinned Mutagen 0.18.1 CLI in two offline, non-root Ubuntu 24.04 Docker/Xvfb
profiles, one English and one Czech. AppImage SHA-256:
`fe3bd4621d245d87445c2feda9fe4bc45b885c5b50c55d6d27237655d74ff588`.
The packaged inspector opened the fixture directly on a fresh profile.
Start and Terminate exposed the hook, exact target and consent controls.
Execute was disabled before consent. In English, approving only the exact
action left Execute disabled, and entering the wrong target phrase produced a
visible rejection without running the hook.

After both consents and the exact phrase, Start ran `beforeCreate`, created
one project sync and transferred the fixture file. Terminate ran
`afterTerminate` and removed that exact sync. The YAML SHA-256, endpoint
file hashes and unrelated session ID matched their expected values. Project
sync IDs were `sync_oSywuDoCuGNXU0j0sfesoDsgawSxjUGp9y2lcLuG4Fn` in English
and `sync_YiR3l0S9AY8MAjwhk4ylWnZ6zgFgr3ird47b0RZ8crR` in Czech.

The Czech container exited 0 without OOM. The English container exited 1 in
the final harness check because it expected `Identifier` where Mutagen
emits `identifier`. A separate verifier copied the files from the exact
stopped container and checked both markers, before/running/after native
snapshots, UI results and endpoint hashes. English and Czech manifests,
captures and logs are under ignored `test-results/mutaui-packaged-project-f48b5ef/`
and `test-results/mutaui-packaged-project-cs-f48b5ef/`, respectively.
The manifest SHA-256 values are
`f09462d78e467fca0889752a4e0a7e64256d916c376d988eeb851c9e7ee78c93`
and `1ed1a39de948405ac2cbb69ac1d4dfbd7b94242428de859946b2c6dbb1a32163`.
Native installed Windows Start and Terminate from the GUI remain open.

### Full local Windows source run (2026-12-12)

The full locked runner on clean `1f7e81fd34c5efddc19581579c70a87e3c055790`,
Windows x64, Python 3.12.10 and pinned Mutagen 0.18.1 exited 0 in 459.47s.
It reported **4,074 passed, 86 approved skips and zero failures or errors**,
with **95.11% branch coverage** (7,523/7,910) and **96.93% combined coverage**
(31,698/32,702). The source integration case
`test_native_project_start_and_terminate_against_isolated_mutagen` passed
with the real CLI and an isolated daemon. All five artifact hashes in the
schema 3 `windows-x64` local-observation manifest were checked.
Manifest SHA-256: `f65fad5f8575325c64ac230e4be3274bd2a5ec137b4070bd0f05f6337e85c4d9`.
Evidence is under ignored `test-results/mutaui-full-win-1f7e81f-standard-profile-a6d8f57b/`.

The initial invocation set `MUTAGEN_CONTROL_CONFIG_DIR` globally, overriding
the paths expected by five profile-resolution and migration tests. Those
five passed after clearing the override and letting the test fixtures own
profile isolation, followed by the clean full run. The failed invocation
remains under ignored `test-results/mutaui-full-win-1f7e81f-7fde9e3b/`.

### Windows portable packages and native launch (2026-12-12)

Clean `6b26e173a45f2e0af5dfb72ef8b66990cbd69269` built the Windows x64
onedir and onefile packages using locked Python 3.12.10, PyInstaller 6.22.3
and PySide6 6.8.3. Both passed PE/CLI version checks, the packaged rendering
and hook-consent self-test, and restart recovery of corrupt settings and
SQLite history. The initial local build invocation needed an absolute
version-info path because its generated spec lives in an isolated output
directory. The corrected build passed both modes. The onedir executable
SHA-256 was `78a5997383321e6014001d4ebf02f393cac2c2e42cfeea2293c78014a0a33084`.
The onefile SHA-256 was
`42758f75e903f9280f300d63ff7505a8fae6a21570132b5a644ab9b32f9fc02b`.
The onedir manifest hashes all 284 payload files, including its Windows Qt
platform plugin. The native-library audit enumerated 90 libraries.

Both exact artifacts opened on the Windows desktop with fresh isolated
profiles and the pinned Mutagen 0.18.1 daemon. The Czech onedir launched
via `--open-folder`, selected the exact session for `Vybraná složka` and
exposed its ID, endpoint paths and Czech detail in Windows UI Automation.
Welcome did not appear. The ordinary English onefile launch showed Welcome
and Escape dismissed it. Both applications exited 0 after Alt+F4. Their
isolated daemons transferred the fixture marker to the intended destination,
preserved the unrelated session and exited 0.

Native monitor capture failed with `IGraphicsCaptureItemInterop.CreateForMonitor`
and `0x80070057`. Tab, text entry and Alt+D did not produce observable
native navigation changes. The eight Qt keyboard regression cases passed
on the same source revision. Complete native keyboard and screen-reader
acceptance and the installed-user workflow remain open.

The package, UI Automation and recovery receipts are under ignored
`test-results/mutaui-win-portable-6b26e17-e6af588e/`. Manifest SHA-256:
`eb13b4e243823e3ace1465215010a8501d74c8091fcc07e2dd770205c4b9ba6e`.

## Linux full-run readiness recheck (2026-12-12)

On exact local `master` HEAD
`de48397939474b7ff7c14e57711e40946682c587`, strict MkDocs completed with
`uv run --locked --no-sync mkdocs build --strict`; output was directed to the
ignored `test-results/docs-site-de48397-20261212/`. The upstream MkDocs
end-of-life notice appeared; the strict documentation build passed.

The host initially reported 4.56 GiB available, then a fresh pre-run check
reported 1.14 GiB while unrelated `klinika-e2e-ci-*` and `immich_ml` containers
were active. The 3.2 GiB acceptance gate was therefore closed; no full test
runner started and no unrelated container was changed. A bounded offline
512 MiB preflight of `mutaui-local-acceptance:verified-1f90341` confirmed its
`uv.lock` SHA-256 matches current master
(`EB3C75FEC1CA0B01A6C9336A30AC9A25A919EB000DEB7FE892197E4E3A3DFB6E`), with
Python 3.12.3, PySide6 Essentials 6.8.3 and Mutagen 0.18.1 (CLI SHA-256
`0A8115A5B0D6462340EB33CC2FE2E18A5FF0EDF28142FF25E10985BD866F39A10`). This
confirms a prepared offline test environment only; full Linux JUnit/coverage,
package installation and native desktop acceptance remain open.

On source commit `9be357647bb2dcafbdd4ef59d8939925abcdf16d`, an offline Docker
preflight confirmed the clean checkout and matching `uv.lock` files, then
stopped before pytest because the launch command contained a mistyped expected
CLI digest. The recorded Linux executable SHA-256 is
`0a8115a5b0d6462340eb33ccfe2e18a5ff0edf28142ff25e10985bd866f39a10`.
A separate 128 MiB probe confirmed Mutagen 0.18.1 and Python 3.12.3. After the
digest check was corrected, the launch guard did not see two consecutive safe
memory and workload samples within 55 seconds. Its last sample was 2.94 GiB.
The full suite did not start. Preflight inputs are preserved under ignored
`test-results/mutaui-full-9be3576-aa3026bd/`.

A guarded run reached pytest on exact clean `master`
`9b56e71547165265f66c7a24cc4c0f354c88ece4`. It used the same pinned image and CLI,
`--init`, no network, a read-only source mount and a 2.5 GiB memory/swap cap.
It reached 4,008 progress markers, including nine failure markers. At the
memory cap a 90-second traceback showed the main thread in `app.processEvents()`
while opening `tests/test_ui_responsive.py`'s demo window. The isolated run was
interrupted, exited 130 and reported `OOMKilled=false`. No complete JUnit or
coverage report was produced. Logs and resource diagnostics are under ignored
`test-results/mutaui-full-9b56e71-892408e4/`.

A 12-test Linux follow-up with a disposable `HOME` and default config path
reproduced four self-test failures. The packaged hook check still selected the
action by its obsolete visible text, leaving `list` selected. The source now
selects `start` by its data ID, and the action dialog refreshes the command
control from the same ID after errors. All 12 tests passed on the fixed working
tree under the same focused Linux setup. Those reports are in the same ignored
directory. The previous forced config path also affected default-profile tests,
so the next full launcher uses an isolated `HOME` without that override. The
late Qt slowdown and complete Linux suite remain open.

A bounded Linux probe isolated one contributor to the late slowdown. After
12 repetitions of the responsive fixture, the old close-only sequence left
12 `MainWindow` instances alive and reached 290,756 KiB RSS. With explicit
deferred deletion it left zero main windows and stabilized at 107,056 KiB
after the same 12 repetitions. The fixture now performs that deletion after
closing each window. Under the same pinned offline image and a 512 MiB cap,
`tests/test_ui_responsive.py` passed all 75 tests in 51.49s. The probe log and
JUnit are in the same ignored evidence directory. A fresh complete run is
still required to evaluate the full runner's resource usage and coverage.

## Complete local Linux source run (2026-12-12)

On clean `master` `49de3838d8b0e9184c7fc077f45f093e996b248e`, the full Ubuntu
24.04 Docker runner exited 0 with **4,051 passed and 101 policy-approved
skips** in 641.62s. Python 3.12.3 used the pinned Mutagen 0.18.1 CLI and the
matching lockfile. The runner used `--init`, a 2.5 GiB hard memory/swap
limit, no network, an isolated `HOME` with the default profile path, and
read-only source. Near 98% progress the container used 1.56 GiB and finished
without an OOM signal. The validated coverage was **95.12% branch**
(7,374/7,752) and **96.69% combined** (30,941/31,999).

The schema 3 manifest is scoped to `local-observation` on `linux-x64` and
records a clean checkout. All five artifact SHA-256 values were independently
matched. The manifest SHA-256 is
`34a58b157c5071cf4a698ac546fdc557c7f76c3a12ab42f0f7bef57897b312dd6`.
It, JUnit, coverage, and the runner log are in ignored
`test-results/mutaui-full-49de383-ec67aff0/`. Hosted coverage aggregation,
package acceptance on the exact candidate, and native distribution, desktop,
and file-manager acceptance remain separate gates.

## Ubuntu Docker package acceptance (2026-12-12)

Built Linux x64 AppImage and DEB 9.8.0 from the archived, fully tested source
`49de3838d8b0e9184c7fc077f45f093e996b248e` in the disposable Ubuntu 24.04 image.
The lockfile matched, PyInstaller 6.22.3 built the portable bundle, the native
library audit passed, and both AppImage tool digests matched their pins.
Artifact SHA-256 values were independently verified:

- AppImage: `6f4fefec0b81dab26faaedf94a75d66ccc2d54176b07f01fb07d3093e0847b57`.
- DEB: `9a41ceffbb979012ea717cfe3123b07eadf6148eac24e1ca157e68128177f934`.

The AppImage ran in extraction mode under Xvfb as a disposable user and
passed the packaged self-test with clean exit. The original build job exited
100 at `apt-get --no-download` when APT rejected its package pathname. The
same DEB was then installed in a new network-disabled container with `dpkg`.
The image normally excludes `/usr/share/doc/*`. Including only this package's
documentation verified all four installed license and notice files. The DEB
passed the same packaged self-test, was purged, and left the test user's
profile marker intact. The self-tests exercise hook consent with a fake
executor. Native desktop, file-manager and Fedora acceptance remain open.
Artifacts and complete verification logs are under ignored
`test-results/mutaui-package-49de383-7247927a/`.

## Fedora Docker AppImage runtime (2026-12-12)

The same Linux x64 AppImage built from
`49de3838d8b0e9184c7fc077f45f093e996b248e` passed the extraction-mode packaged
self-test on Fedora 45 x86_64 under Xvfb. The runtime container had no network,
used UID/GID 10001, mounted the artifact read-only and exited 0 without OOM.
It verified the AppImage SHA-256
`6f4fefec0b81dab26faaedf94a75d66ccc2d54176b07f01fb07d3093e0847b57` and printed
both the UI rendering and fake-executor project-hook consent markers.

The official Fedora base manifest was
`sha256:53d138f25f6738257c78553d51369b662efc0e0eb1cd1556a2fe0ad5a115be88`.
Host memory protection interrupted the dependency setup at 0.44 GiB free;
the same preparation container later resumed and exited 0 before the offline
runtime check. The initial stop, resumed setup and runtime logs are under
ignored `test-results/mutaui-fedora-49de383-c5bd877e/`. Native Fedora and Ubuntu
desktop behavior, FUSE on the native target, and Nautilus/Dolphin/Nemo menu
acceptance on this candidate remain open.

The same SHA-256-verified AppImage installed and removed all three per-user
file-manager entries and their ownership manifest on Ubuntu 24.04.5 and Fedora
45 in disposable, network-disabled containers. Both runs preserved an
unrelated marker. The generated Nautilus and Nemo scripts passed a single
directory with spaces and Czech characters as one exact argument and rejected
empty and multiple selections. An inert recorder at the generated executable
path captured those arguments. The real AppImage was restored and rehashed
before removal. The Dolphin entry had both labels, an executable permission
bit, the single-directory declaration and a quoted AppImage path. Actual menu
discovery and activation remain unverified. The first Fedora probe reached
installation but lacked `cmp`; rechecks on both distributions used SHA-256
comparison and exited 0. Logs are in the same ignored evidence directory as
`fedora45-file-manager-recheck.log` and `ubuntu2404-file-manager-recheck.log`.

On Ubuntu 24.04 Docker with Xvfb, the real Nemo 6.0.2 context menu
showed **Scripts → Open folder in MutaUI**. After selecting the fixture
directory by name, clicking that menu item launched the SHA-256-verified
AppImage from source `49de3838d8b0e9184c7fc077f45f093e996b248e`. The app's
Sync detail exposed the exact live Mutagen 0.18.1 session ID
`sync_VDtePSNi6L3irObSvBciePz7Msw7riDDhHIgOVW6F2z` and the selected local
endpoint `Vybraná složka`. The first-run Welcome dialog covered part of the
already selected detail. The test container ran without network, exited 0
and reported no OOM. A diagnostic click in a blank part of the row had opened
the background menu with no selection; template setup also needed Xvfb before
querying Nemo's version. The successful run and screenshots are under ignored
`test-results/mutaui-nemo-49de383-ac6929da/`. Nemo activation is verified for
this Ubuntu/Xvfb setup. The native desktop and exact-candidate Nautilus and
Dolphin activation remain open.

The exact AppImage also passed real Nautilus 46.4 activation on Ubuntu 24.04
Docker/Xvfb. With a matching and an unrelated Mutagen 0.18.1 sync session
present, the selected folder `Vybraná složka` was opened through
**Scripts → MutaUI → Open folder in MutaUI**. The resulting Sync detail exposed
matching native ID `sync_HpPR9uTe4tggK9ioLxhWWZAtUsW8tc2YF0iz2JbTZEs` and both
expected endpoints. The isolated container ran without network, exited 0 and
reported no OOM. The initial GTK accessibility probe did not expose the folder
coordinates, so the successful clicks used the isolated display captures.
Logs, menu screenshots and the exact-ID accessibility dump are under ignored
`test-results/mutaui-nautilus-49de383/`. This closes the Nautilus activation
check for the container setup. Dolphin on this candidate and native desktop
acceptance on both distributions remain open.

Dolphin 23.08.5 with KIO 5.115 completed the same real-menu check on
Ubuntu 24.04 Docker/Xvfb. **Open folder in MutaUI** opened the matching
live Sync detail from the exact AppImage. The detail showed Mutagen 0.18.1
session ID `sync_RWhb7ITFQNLNqoviuYPyJnhmZtLxs5yn9WvyQtmR9Cg`, the selected
folder `Vybraná složka` and the expected destination. A subsequent flush of
that exact session transferred an identical fixture marker. The unrelated
destination remained untouched. The network-disabled container exited 0
without OOM. Menu and detail captures, accessibility output and container
state are under ignored `test-results/mutaui-dolphin-49de383/`.
Nautilus, Dolphin and Nemo activation passed on that Ubuntu/Xvfb candidate.
See the first-run launch target below for the later AppImage on Fedora.

## First-run launch target

The first-run Welcome dialog no longer covers an explicitly requested folder,
session, native project or Session Doctor on a fresh startup. The ordinary
launch still schedules onboarding, and a targeted launch leaves the
completion flag unset on a new profile. In an offline Ubuntu Xvfb source
check, the live Mutagen 0.18.1 Sync detail for `Vybraná složka` exposed the
exact fixture session ID without the dialog. A separate fresh ordinary launch
showed the dialog. The Windows main-window, launch-output and instance
lifecycle regression suite passed 578 tests with one skip.
Captures and AT-SPI output are under ignored
`test-results/mutaui-targeted-onboarding/`. The AppImage receipts above apply
to the earlier product source.

The new Ubuntu 24.04 Docker AppImage and DEB built from
`f48b5ef9bb9a4010ab0e936845eb20a831cd22f5` passed native-library inspection,
non-root packaged self-tests, and DEB installation and purge with the
test profile marker intact. The independently checked SHA-256 values were
`fe3bd4621d245d87445c2feda9fe4bc45b885c5b50c55d6d27237655d74ff588` (AppImage)
and `b8f890baad17b75dd5ce4ff7905a8f9aafdc2ef7838b892206779efdb782d612` (DEB).
The same AppImage passed its extraction-mode self-test on Fedora 45/Xvfb.

In a separate offline Ubuntu container, both packages opened a real
Mutagen 0.18.1 Sync detail for a new profile and an explicit
`--open-folder` request, without showing Welcome. Separate ordinary
launches of both packages showed Welcome. The container exited 0 without
OOM. Build evidence is under ignored `test-results/mutaui-package-f48b5ef-e86323de/`.
Screenshots, accessibility output and Fedora receipts are under ignored
`test-results/mutaui-targeted-onboarding/`.

The full Ubuntu 24.04 source runner then passed on clean
`19b37f9febc5ea28afe59c2c80cf50b4609f0ee8`, which differs from
`f48b5ef` only in the roadmap and plan. It ran offline with pinned
Mutagen 0.18.1, Python 3.12.3, `--init`, and the 2.5 GiB hard memory/swap
cap. Pytest reported **4,059 passed and 101 policy-approved skips** in
579.17s. Coverage was **95.13% branch** (7,376/7,754) and
**96.69% combined** (30,944/32,002). The runner exited 0 without OOM.
All five artifact hashes in its clean `linux-x64` local-observation
manifest were verified. Manifest SHA-256:
`608d4c3dfeee6502ddebe85fd0d437db96b5a0a4ab3c4c6f314b126af2bfa8a2`.
Logs, JUnit and coverage are under ignored
`test-results/mutaui-full-19b37f9-780cc64d/`.

The new `f48b5ef` AppImage also passed real folder-menu activation in Nemo
6.0.2, Nautilus 46.4 and Dolphin 23.08.5 on Ubuntu Docker/Xvfb. Separate
offline containers verified the AppImage hash, entered each menu with a
Unicode folder selected, and opened the matching Sync detail among two live
Mutagen 0.18.1 sessions. Each detail exposed its exact native ID and both
endpoints with no Welcome dialog. Each selected session then transferred
the fixture marker, and each unrelated destination remained untouched.
All three containers exited 0 without OOM. Menu and detail captures,
AT-SPI and runner logs are under ignored
`test-results/mutaui-file-managers-f48b5ef/`.

The same AppImage passed real menu activation in Nemo 6.8.5, Nautilus 51.1
and Dolphin 26.08.3 on Fedora 45 x86_64 Docker/Xvfb in extraction mode.
Each offline container ran as a disposable user and verified the AppImage
and Mutagen 0.18.1 hashes. The menu opened the Sync detail for the selected
Unicode folder among two live sessions, with the exact ID and both endpoints
visible to AT-SPI. No Welcome dialog appeared. Each exact-ID flush transferred
the fixture marker with matching SHA-256, leaving the other destination
untouched. All three containers exited 0 without OOM. Captures, accessibility
output and hashed receipts are under ignored
`test-results/mutaui-fedora-menus-f48b5ef/`. The `evidence.json` SHA-256 is
`99c04a651134e4b4a9d049783597f13174adeeb3f666a21e4e95132993b23206`.
Native clean-user desktop and FUSE acceptance remain open on both distributions.

### AppImage mount and Fontconfig check under WSLg (2026-12-12)

Ubuntu 24.04.5 and Fedora 45 under WSL2/WSLg ran the exact `f48b5ef` AppImage
as UID 65534. The standard launcher created a read-only FUSE mount and
`AppRun` relaunched from an extracted copy. The UI and project-hook consent
self-test markers were present and the processes exited 0. A separate direct
invocation of `AppRun` inside each held mount confirmed the executable path
under `/tmp/.mount_…`, both self-test markers and removal of the mount after
exit. The first Fedora harness attempt stopped because the WSL image lacks
`awk`. The Bash-only checks passed on retry.

Fedora's host Fontconfig rules produced 45 warnings when the baseline AppImage
loaded its bundled Ubuntu Fontconfig. In a separate extracted copy, moving
only `libfontconfig.so.1` out of the loader path let both distributions load
their host Fontconfig, pass the same self-test and emit zero Fontconfig
warnings. Linux package staging now omits the build-host Fontconfig library
from both the AppImage and DEB payloads. The DEB already declares `libfontconfig1`.
CI and release inventory the unpacked AppImage payload for the Linux SBOM.
Baseline logs and hashes are under ignored `test-results/mutaui-appimage-fuse-f48b5ef/`.
Baseline manifest SHA-256:
`474fe0e9dd8c7d3538dd817fa676aea84c2dd370f1cb35b2ad7f2cd92e605fcf`.

Ubuntu Docker rebuilt both packages at `46b2dad248158824d7beb57fbc3c89cb0325ff55`
using the verified `f48b5ef` portable app bundle. Application sources, assets
and lockfile were identical. The build checked the unpacked AppImage and DEB
contents, ran their non-root self-tests, installed and purged the DEB, and
verified that the isolated profile marker survived. The container exited 0
without OOM. AppImage SHA-256:
`eba69578d804844d2d4c5e0f725186be374351ec972b3c2070400b3328988278`.
DEB SHA-256: `b9c28530cadfa0a787dc22b090b6ab107cef97e54d83a34b3454cfbb80d8e717`.
Both WSLg environments ran the rebuilt AppImage directly from read-only FUSE,
passed the self-test, reported zero Fontconfig warnings and released the mount.
The normal Fedora launcher also passed with `/lib64/libfontconfig.so.1`
confirmed by the loader trace.

Nemo, Nautilus and Dolphin all opened the selected live Sync session from the
rebuilt AppImage on Ubuntu 24.04 and Fedora 45 Docker/Xvfb. All six offline
containers verified the exact session ID and endpoints in AT-SPI, no Welcome
dialog, matching marker transfer and an untouched unrelated destination.
Each exited 0 without OOM. The package and menu manifests are under ignored
`test-results/mutaui-repack-46b2dad-017179ea/`. SHA-256 values are
`a67347c78631fea158c2748b52ed2e3a49fa39608aa6d0d4f03f986a14f1ddf9`
for `evidence.json` and
`38012e8eb920f7d1f054ee236cae3e038a8a579235759216daf5e07582baf35e`
for `desktop-menus.json`. Native clean-user desktop and FUSE acceptance
remain open.

### Debian upgrade, rollback and purge in Ubuntu Docker (2026-12-12)

An offline Ubuntu 24.04/Xvfb container installed published DEB 9.7.0,
upgraded to the `46b2dad` DEB 9.8.0, rolled back to 9.7.0, upgraded again
and purged 9.8.0. The stable baseline was published from `3b2db79`. Its
package SHA-256 `044bb0d844fb6b05189771c2b1f649b2a2b76f52ccd51aa7a705a9db3a90141c`
matched both the release asset digest and its published checksum file.
[Published 9.7.0 release](https://github.com/Harfusha/MutaUI/releases/tag/v9.7.0)
The candidate SHA-256 was
`b9c28530cadfa0a787dc22b090b6ab107cef97e54d83a34b3454cfbb80d8e717`.
Each installed executable matched its package entry and reported its version.

At all four GUI launches, the disposable unprivileged user opened the same
exact native Sync ID. Pinned Mutagen 0.18.1 transferred the phase marker and
the unrelated destination remained untouched. Each GUI closed normally.
Both 9.8.0 launches fit the 1280×800 test display at 1232×728. Both 9.7.0
launches opened at 1480×940. AT-SPI showed the retained Czech session note
with the localized `POZNÁMKA` caption in 9.8.0.

The default XDG profile retained its Czech language, light theme, session
note and notification setting. The two rows actually recorded by the first
old-version GUI were compared field for field after upgrade, rollback,
re-upgrade and purge. SQLite integrity was `ok` at each checkpoint. The final
database had eight rows. Purge removed the executables and retained the
profile and both disposable Mutagen session IDs. The daemon and container
exited 0 without OOM.

The receipts and screenshot pairs are under ignored
`test-results/mutaui-deb-upgrade-46b2dad/run-full-history/`. Manifest SHA-256:
`c3d2b74b7f603c628b17ad27850d18d2a831b178bbd2b056436d72d7d4e508ae`.
Native target-desktop and upgrade acceptance remain open.

## Empty-state accessibility and watcher regression (2026-12-12)

The exact `ee8d1f5` AppImage ran in two offline Ubuntu 24.04 Docker/Xvfb
profiles, Czech Sync and English Forwarding. An independent AT-SPI2 client
over D-Bus received exactly one announcement when the visible empty list
became unavailable after stopping the isolated Mutagen 0.18.1 daemon.
Refreshing the same unavailable state produced no duplicate. After the
daemon restarted, the client received exactly one announcement of verified
emptiness. Both announcements carried the accessible label's exact text.
The first-session creation button disappeared during the outage and returned
when a new empty snapshot was confirmed.

After creating a disposable session for each page, Alt+D moved focus from its
table to the detail containing the exact native ID and scrolled it into view.
Tab moved focus to Session settings. AT-SPI focus events and screenshots
confirmed the transition. Both AppImage and daemon processes exited 0 in
each container. The paired manifest and captures are under ignored
`test-results/mutaui-atspi-ee8d1f5/` and `test-results/mutaui-atspi-ee8d1f5-en/`.
Manifest SHA-256: `2831943fa8404f8971525589171b5eb997cb59496386f669756287b27a42579b`.
Screen-reader speech and native Windows, Linux and macOS desktop acceptance
remain open.

On exact local `master` HEAD `a381e9e692dacae08ee02b02f7417e1d383cc596`,
Windows Python 3.12.10 ran
`uv run --locked --no-sync pytest -q -p no:cacheprovider tests/test_empty_state_truthfulness.py tests/test_project_watch_process.py`:
**20 passed in 19.08s**. The four announcement cases confirm one polite
`QAccessibleAnnouncementEvent` when a visible English or Czech session-list
heading changes, no announcement while that heading is hidden, and no duplicate
on refresh. The accessible Name matches the displayed heading. Watcher process
regressions passed in the same run.

This verifies the Qt accessibility API event and watcher behavior in automated
tests only. It does not verify delivery by a native screen reader, complete
keyboard traversal, independent usability, reference hardware or the interrupted
eight-hour soak. Those physical acceptance items remain open.

## Sync detail startup control (2026-12-12)

The Linux accessibility capture above exposed a registration action on a platform
where Mutagen cannot register at sign-in. Sync detail now hides that control when
registration is unsupported or unverified and explains why in English and Czech
next to Pause and Resume. On supported platforms the confirmation text
describes the immediate pause and the effect of registration on unpaused sessions.

Ubuntu 24.04 Docker/Xvfb ran exact source
`c9794387edf5fa1d7507dd0a09ec59e6733fd934` with separate non-root English and
Czech profiles and SHA-256-verified Mutagen 0.18.1. In both profiles a new
disposable local session synchronized a marker. The matching live session ID
was present in the accessibility tree. The localized note was visible below
Pause, Pause was enabled, and the registration button was absent. The app and
daemon exited 0 in each profile. Screenshots, accessibility trees and receipts
are under ignored `test-results/mutaui-startup-detail-20261212-recheck/`.
Manifest SHA-256: `e45d23d117e0f6f920055c74d133547d8ec541638a7ad64b3176edeeacd2d6d8`.
On the same source, 37 focused Windows Qt tests passed, including startup and
focus regressions. Supported-platform registration and native desktop
acceptance remain open for the current candidate.

The sync context menu follows the same registration availability as the
detail. For a running session without registration, its action now offers
to enable start at sign-in. The Czech bulk Resume label uses the same verb
as individual sessions.

On source `8f68f3263a229c213b38060ed897aca53182a355`, Windows Qt passed 29
focused tests for the context menu, startup controls and adjacent session
actions. The context menu cases cover registered, unregistered, unknown,
and unsupported registration, demo mode, and forwarding.

Ubuntu 24.04 Docker built the Linux x64 AppImage and DEB from that exact
source using the locked dependencies. Both packaged self-tests ran in Xvfb
as a disposable non-root user and passed with project hooks required and a
clean shutdown. The DEB installed successfully, included the expected license
files, and left the per-user marker intact after purge. The container exited 0.

| Package | SHA-256 |
| --- | --- |
| AppImage | `6a0da941dbbbe8b479d8c313608ee95717c5c7a3149d4170e2d8f3f1a5ee21e8` |
| DEB | `8ad708e9d548bb216d4a6ffed469e9e929cbbd3b8516b62b00bc9dd1ae6a60bf` |

The build receipts are under ignored `test-results/mutaui-package-8f68f32/`.
Manifest SHA-256: `a6d45f459d8f4359c0404294bf937294c578128e2aeba919ae8713c30a27f67d`.

The exact AppImage opened the session context menu in Czech and English
against live isolated Mutagen 0.18.1 in offline Ubuntu Docker/Xvfb. Both
screenshots show Pause and Sync now and omit the unsupported sign-in action.
The main-window accessibility tree confirms the localized detail note and
the Czech **Obnovit vše** button. The AT-SPI traversal did not enumerate the
popup items. The menu's screen-reader behavior remains unverified. Captures
are under ignored `test-results/mutaui-startup-context-8f68f32-visual/`.
Manifest SHA-256: `4d785b7372c5e5d61d9206e3a512d7be06611fdbe5589262bb25b23fd827ffac`.

The focused table in the exact AppImage opened the menu with the Menu key in
both languages. AT-SPI focus events included localized menu-item names during
arrow navigation and restored table focus after Escape. Shift+F10 did not
open the popup there. The Sync and Forwarding tables now bind Shift+F10 to
the existing menu for the current visible session so keyboards without a
Menu key can open it. Native screen-reader speech remains open.

Exact source `7b6e996dd701516f3d18db031a692eaa99dba839` passed 33 focused
Windows Qt tests. The shortcut tests select the second of two identically
named rows by native ID and verify that the search field and an invalid row
do not open the menu.

Ubuntu 24.04 Docker/Xvfb ran that exact source with separate disposable Czech
Sync and English Forwarding profiles and pinned Mutagen 0.18.1. Tab reached
the correct table, Shift+F10 opened its menu, three Down presses produced
AT-SPI focus events with the exact localized item names, and Escape returned
focus to the same table. Both profiles exited cleanly. The event logs and
screenshots are under ignored `test-results/mutaui-shiftf10-7b6e996/`.
Manifest SHA-256: `70873a1683c7dc945a690db64bcf55a1aeac66515836c83c167c0fb84cc1c1fe`.

## Orca speech in Ubuntu 24.04 Docker (2026-12-12)

Exact source `f82b0509295acc2fe7782b5ee1a442ee7b63790f` ran in Xvfb with
Orca 46.1, Speech Dispatcher 0.12.0~rc2, eSpeak NG 1.51 and an isolated
PulseAudio sink. The container's network was disconnected before running
MutaUI. Disposable profiles used pinned Mutagen 0.18.1.

In Czech Sync and English Forwarding, Shift+F10 opened the selected session
menu. Each of three Down presses produced a localized AT-SPI focus event, a
matching Orca speech entry and a separate non-silent WAV from the sink.
The Czech profile selected language `cs` for speech. Escape returned focus to
the originating table. Both app and daemon processes exited cleanly.

A separate English Sync run started with an empty list. Stopping the isolated
daemon produced one `Session list unavailable` announcement. A second
refresh during the outage did not repeat it. Restarting the daemon produced
one `No sync sessions yet` announcement. Orca logged one utterance and the
private sink captured audio for each transition.

The WAV files, package versions, logs and receipts are under ignored
`test-results/mutaui-orca-f82b050/`. Menu manifest SHA-256:
`5c95f0ffb26c52efdb46db2e949ef8e8deab7ca525a7fa5b6419a5b04cf025ca`.
Announcement manifest SHA-256:
`979e0aaa1c40f50f4c2c5bfef13292dcda0c5f54aa649d7891bf969720dc4096`.
These observations cover the exercised Orca paths in Docker. Native desktop,
installed Windows Narrator and macOS VoiceOver acceptance remain open.

## Narrator with installed Windows candidate 24e5935 (2026-12-12)

Windows 11 Pro build 26300 ran the already-installed 9.8.0 executable from
`24e5935f2c323fd551042c51a3bca6dde109bf2d`, SHA-256
`be96bb6facef3b1bb9f9a1fd2cbd930dd81c1066ead6398f2e0f80318ac56344`.
It opened the exact ID of a real local sync by `--open-session`. The app and
the pinned Mutagen 0.18.1 daemon used separate disposable directories. The
test marker matched at both endpoints before launch and after closing.

Narrator Speech Recap showed the spoken Czech session detail after focusing
its text by mouse. The recap included `narrator-fixture`, `sleduje změny`, the
exact native ID and both endpoint labels. The automation helper could only
read the recap window title through Windows UI Automation, so the speech
evidence comes from the visible Speech Recap window.

After exiting Narrator, a separate native keyboard check moved the visible
focus from the selected table row into the detail with Alt+D. Tab moved the
visible focus to **Nastavení relace**. Windows UI Automation still reported
the search field as focused. The app closed with Alt+F4 and the isolated
daemon exited 0.

The captures and receipts are under ignored
`test-results/mutaui-installed-narrator-24e5935/`. Manifest SHA-256:
`d6c9bb7a8590c8861478ca5669fc5ab82f82a5dd01518d019fca7e2abb4ffb5f`.
The installed speech and keyboard observations apply to this Czech sync
and this installer candidate. Keyboard navigation with Narrator active and
installed accessibility on a fresh current-source candidate remain open.

## Local Windows packages from e5e132b (2026-12-12)

Windows 11 Pro build 26300 built the portable folder, single-file EXE and
Inno Setup installer from clean archived source
`e5e132b6ad82c4f7bbd8cad24403fe5f410af5e9`. The build used Python 3.12.10 and
locked PyInstaller 6.22.3 and PySide6 Essentials 6.8.3. The portable ZIP
matched all 288 files in the portable folder by path, size and SHA-256.

Both EXEs passed PE version and CLI checks, the packaged rendering and
project-hook consent self-test, and restart recovery of settings and SQLite
history. The first recovery attempt picked up the caller's
`MUTAGEN_CONTROL_CONFIG_DIR` and could not read the intended fixture. The
recovery runner now explicitly selects the disposable fixture profile. Both
unchanged EXEs passed again with a distinct caller profile configured. The
caller settings hash and directory contents stayed identical.

| Artifact | SHA-256 |
| --- | --- |
| Portable ZIP | `8e23c2ba5ee6af16ee10e36ccd09f60d97c77a60f4c62ac10c293d59f1cf1f91` |
| Single-file EXE | `d8333d7fe1a5b09e5d5f584140e9edd6bab415e5fc284c337d663621d376aadc` |
| Installer | `f304c4d3da5ecb6ffe6c7f6735562ddef23e13a1f85901c88359417a775ed0dd` |

The build receipts, executable checks and artifacts are under ignored
`test-results/mutaui-win-package-e5e132b/`. Manifest SHA-256:
`f1f0e85281eaadcc8e055844e47ed9fbda6757f00d742259c5cae21ecce2eae4`.
The unsigned setup was compiled and hashed. Its installation lifecycle and
installed Narrator acceptance remain open for this candidate.

## Narrator keyboard path in the e5e132b portable ZIP (2026-12-12)

Windows 11 Pro build 26300 ran a fresh extraction of the exact portable ZIP
above. The executable SHA-256 was
`01eef75192f112abdbc77633b12729ce4edffb5cd90fda6aa8050da40e320143`.
It opened one live English sync by its native ID under a separate MutaUI
profile and pinned Mutagen 0.18.1 daemon. The fixture marker matched at
both endpoints before launch and after closing.

With Narrator active, Shift+F10 opened the menu from the selected table row.
Down moved through **Add to Favorites**, **Copy ID**, and
**Copy Path / Endpoints** without invoking them. Escape returned focus to
the row. Alt+D scrolled and focused the detail, and Tab moved to
**Session settings**. Narrator Speech Recap showed all three menu names,
the returned row, the full session detail and the final button. The
automation helper still reported the search field as focused in the main
window. The screenshots and visible Speech Recap establish the observed
keyboard and speech sequence.

The app closed with Alt+F4 and the isolated daemon exited 0. Evidence is under
ignored `test-results/mutaui-portable-narrator-e5e132b/`. Manifest SHA-256:
`19e4909d3820c9bb4298db6bc8171a60ba94fa0534fd1f8abb800be4856f21d1`.
This verifies the English portable sync path. Installed accessibility for
the current installer, other desktop targets and the soak remain open.

## Native project hooks with isolated Mutagen (2026-12-12)

On local `master` source `bf897b991a95e3e31bdf988c7910393113e18fbb`, the
working integration test (SHA-256
`14ed4f195f2d48db6ca7f600255697307912f235305e11a2a4da8e2e95c1120e`)
exercises `beforeCreate` and `afterTerminate` against isolated Mutagen 0.18.1
daemons. Missing per-action hook consent rejects both actions before the hook
runs, writes an audit row, or changes the exact session set. With consent, the
test verifies one project session is added and removed while an unrelated
session remains, a fixture file synchronizes, the project YAML stays byte-for-
byte unchanged, and each prepared audit event pairs with its verified
completion event and exact hook name.

Windows Python 3.12.10 passed the focused project dialog, action authority,
project action and native integration set: 95 passed, zero failures or skips
(JUnit under ignored `test-results/mutaui-native-project-hooks-bf897b9/`).
Ubuntu Docker/Xvfb independently verified the exact source commit, test-file
hash, lockfile and Mutagen CLI hash
`0a8115a5b0d6462340eb33ccfe2e18a5ff0edf28142ff25e10985bd866f39a10`:
1 passed in 5.24s; container exited 0 without OOM. Both runs use temporary
profiles, endpoints and daemon data. These tests establish the exercised
project-hook consent and exact-session behavior only; they do not prove
external SSH/hooks, native Linux or macOS desktop acceptance, a daemon-wide
conflict fence, manual conflict-write safety, or the interrupted eight-hour
soak. Those acceptance gates remain open.

## Offline EN/CZ visual sweep on `b0a0539` (2026-12-12)

The documented `scripts/gui_capture.py` workflow rendered all 11 navigation
pages and five dialogs in English and Czech at 1280×800, light theme, Advanced
mode and 100% scale. I inspected all 32 screenshots. No horizontal overflow
appeared. Longer pages and forms show a vertical scrollbar; pinned dialog
footers stay visible while the content scrolls. The endpoint comparison
shows the selected session and its status on separate, readable lines.

Screenshots and per-image SHA-256 values are under ignored
`test-results/ui-acceptance-b0a0539-{cs,en}/`; manifest SHA-256:
`33036b5eabfd9bca6e20f6459f694a5c279a17b5d09fdbbb2da3d1253a577f39`.
This is offline demo rendering with synthetic data. It does not establish
interactive native desktop behavior, tooltip activation, duplicate-name
selection, screen-reader speech, or platform/install acceptance; those gates
remain separate.

## Session Doctor privacy workflow fixtures (2026-12-12)

On exact local `master` HEAD `198285030dfdbe8cc094fe29b758c4555ba4c787`,
`tests/test_diagnostics_workflow.py` and `tests/test_session_doctor.py` passed
25 tests; `tests/test_troubleshooter_dialog.py` passed 30 tests. Coverage
includes current versus stale/unverified diagnosis, EN/CZ sensitive-content
disclosures, and the declined sensitive copy/export flow. Source presents a
confirmation before copying or exporting raw session details. These offline
fixtures do not compare diagnosis quality to a real incident; no sanitized
incident was available, so that acceptance gate remains open.

## Safe diagnostic export allowlist (2026-12-12)

On exact local `master` HEAD `248db40`, `tests/test_insights.py` passed all
18 tests. The `safe_diagnostic_report` contract is a strict allowlist that
omits session IDs and names, paths, hosts, authentication data and errors;
unknown upstream fields stay excluded. Session log messages remain omitted by
default, with separate explicit controls when a user chooses to include them.
This verifies the synthetic export contract, not comparison against a real
incident or review of a user-generated report.

## Session empty-state accessibility follow-up (2026-12-12)

On exact local `master` HEAD `6629a5e0a7335c59e21fb46077622fd44322da0e`,
Windows Python 3.12.10 ran `tests/test_empty_state_truthfulness.py`:
8 passed in 3.32s. The focused Qt offscreen test covers EN/CZ and
visible/hidden session pages. It checks accessible Name against the visible
heading, exactly one polite `QAccessibleAnnouncementEvent` for a changed
visible heading, and no duplicate on repeated refresh. This verifies Qt event
dispatch at the widget boundary; spoken output with Narrator or another screen
reader on the fresh installed candidate remains unverified.

## Installed Windows 9.8.0 user verification (2026-12-11)

The owner-approved setup SHA-256
`BA1C0FCD63B84DB968BD67DF6B24173498D75DEEB134C64BDA8FE699B1A273BC`
completed a per-user install with exit code 0, without optional shortcuts or
restart. Windows registered version 9.8.0 under the current user. The installed
`MutagenControl.exe` SHA-256 is
`BE96BB6FACEF3B1BB9F9A1FD2CBD930DD81C1066EAD6398F2E0F80318AC56344`; on
2026-12-12 it still reports product/file version 9.8.0 with that exact hash.
The installed executable passed
`scripts/run_self_test.py --require-project-hooks --timeout 60` with exit code
0. Retained ignored logs:
`test-results/package-24e5935/root-install-20261211.log` and
`test-results/package-24e5935/root-installed-self-test-20261211.log`; the
self-test log reports rendered UI pages/server groups and verified project-hook
consent.

This proves the approved installer and self-test for that exact candidate. It
does not prove native hook execution through the installed UI, acceptance of
the newer `e5e132b` setup, or completion of the eight-hour soak.

## Isolated acceptance for Windows setup candidate e5e132b (2026-12-12)

The setup artifact from source
`e5e132b6ad82c4f7bbd8cad24403fe5f410af5e9` has SHA-256
`F304C4D3DA5ECB6FFE6C7F6735562DDEF23E13A1F85901C88359417A775ED0DD`. Its
Inno Setup configuration uses AppId `{A247AF73-13F8-4D45-B7FC-F0AB374677A0}`
and defaults to `{localappdata}\Programs\Mutagen Control`, the same identity
and path as the existing approved 9.8.0 installation. This candidate was not
installed. Host checks found no `WindowsSandbox.exe`; Docker engine reports
`linux`; Hyper-V VM enumeration returned an authorization denial. Do not treat
this as an isolated install or overwrite the existing app. Native setup and
installed-UI acceptance need an operator-provided disposable Windows VM or
separate Windows machine.
