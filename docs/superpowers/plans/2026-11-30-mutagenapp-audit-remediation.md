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

## Current audit continuation (2026-12-01, HEAD `1dd72baff4d80a7a7205d5be80b6ed96cc7bbfc8`)

### 9.6.0 audit disposition

The current changes are uncommitted. The table maps the ten findings to the
evidence collected for this candidate; simulated boundaries and disabled
prototype paths are identified explicitly.

| Finding | Current disposition and evidence |
|---|---|
| 1. Forward shared socket settings | Effective settings are normalized in the replacement post-check. `test_forward_controller_real_planner_and_backend_verify_or_restore` exercises the UI controller, renderer, planner, backend, provenance and restore with a simulated CLI boundary. |
| 2. Windows conflict replacement race | Production writes are disabled and the reason is visible. `test_windows_prototype_overwrites_competing_posix_rename` reproduces the overwrite on Windows. A safe writer remains unproven. |
| 3. Modified Linux integration hooks | Migration verifies ownership before writing. `test_migration_refuses_user_modified_owned_hook_before_writing` checks preservation. |
| 4. Moved AppImage | Install migrates verified legacy integration and removal accepts verified legacy ownership. `test_install_migrates_integration_after_versioned_appimage_move` and `test_remove_verified_legacy_integration_without_old_executable` exercise filesystem operations. |
| 5. Endpoint parsing | `test_create_controller_verifies_endpoint_and_saves_provenance` covers the seven reported forms through the production UI controller, create planner, post-check, and provenance store with a simulated CLI boundary. |
| 6. Staging progress | `test_preflight_ignores_staging_progress` covers the fingerprint; `tests/test_reconfiguration.py` covers the runtime metadata validation. |
| 7. Unrelated conflicts | `test_manual_resolution_ui_uses_fresh_exact_session_and_flushes_only_it` checks selected-conflict post-checks with the gated path enabled in the test. Truncated and malformed conflict lists fail closed. |
| 8. Pending history purge | `test_purge_keeps_history_visible_until_pending_delete_finishes` and `test_pending_purge_keeps_evicted_entries_alive_until_completion` cover new entries and identity reuse. |
| 9. Disconnected recovery | `test_disconnected_session_retains_recovery_until_fresh_healthy_snapshot` covers the transition and delayed notification. |
| 10. Manual release source SHA | `test_ci_report_accepts_explicit_source_sha_for_manual_tag_checkout` and the evidence manifest test cover distinct workflow and candidate SHAs. A hosted dispatch for the resulting candidate remains unverified. |

The previous-version profile fixture and migration backup tests cover source
behavior. They do not replace the Windows installer lifecycle on hosted CI.
Real Mutagen 0.18.1 forwarding replacement passed on Windows and Ubuntu:
shared socket permissions were reproduced, an endpoint override was verified,
and the new session resumed. An injected first post-check failure exercised
cleanup, actual restoration, post-check and resume against the real daemon.
After these additions the full Windows runner passed **2010 tests, 2 skips**
with **4454/4686 = 95.05%** branch coverage, and the Linux runner passed
**2005 tests, 8 skips** with **4447/4686 = 94.90%**. Linux used the
46-file transfer manifest
`5983b16aca9f6047f15e69cf045ebeed40aebd2834a174bc2e99faf482a62987`,
followed by a hash-verified test update
`fe3fa3d95d020b1bfee4a218197bc707d7a802181d87952c4d1018ca8c2d14d0`.
The process-storm test now observes exact isolated CLI launches directly;
an earlier full run failed to observe one using process-table sampling.
Real Mutagen 0.18.1 creation and post-checks passed for `tcp4`, `tcp6` and
`npipe` on Windows and for `tcp4` and `tcp6` in Ubuntu Docker. These
isolated test sessions were paused; the test also verifies provenance storage.
The subsequent full Windows runner passed **2008 tests, 2 skips**, with
**4454/4686 = 95.05%** branch coverage, including this integration test.
The complete Linux runner subsequently passed 2003 tests, 8 skips, and the
branch gate at 4447/4686 (94.90%); static checks passed. The transferred
candidate matched 46 changed files using manifest SHA-256
`515fc23630ceaba8a8eabc0a06ef4c838848733fe2e6635e24aaf64b6a2e5633`.
The seven endpoint create scenarios passed through the controller on Windows
and in Ubuntu Docker. The adapter-level and controller-level Linux cases
passed together (14 tests); the CLI boundary was simulated. The Docker copy
matched 46 changed files using manifest SHA-256
`d4be51e18ec4f9d9bc7b6ddbc9693f6cb325fe7a00702a213679558c6b0647d5`.
The forwarding controller apply and restore scenarios also passed with their
related replacement tests on Windows and Ubuntu Docker (50 tests on each).
The CLI boundary was simulated. The Linux candidate matched 46 changed files
using manifest SHA-256
`4be47c570a6e4da450687d387141e0c6a2b1f097cb6bf1ce18288eda968e2ff8`.

- A native Windows regression now reproduces the precise destination race: a competing `FileRenameInfoEx` replaces the destination after hashing, and the gated prototype overwrites the competitor. The production gate remains disabled; the test demonstrates the defect rather than proving a safe writer. Added the exact platform skip to Linux and macOS policy.
- Windows runner after adding the native race and profile migration tests: **1989 passed, 2 skipped, 1 failed**. The project-start integration post-check timed out connecting to its isolated Mutagen daemon. The same test passed in a separate focused run, but the complete runner remains failed; this is not a passing CI receipt.
- A subsequent full Windows runner passed **1990 tests, 2 skips**, with **4452/4686 = 95.01%** branch coverage. The earlier failed project test also passed three isolated repetitions. The original timeout remains unexplained; the successful rerun does not establish its cause.
- Linux Docker rerun after the Windows race regression and migration integration test: **1985 passed, 8 skipped**, **4445/4686 = 94.86%** branch coverage, all runner gates passed, and **5 OpenSSH tests passed**. Static checks passed. The transferred candidate's 45 changed files matched SHA-256 manifest `8d6f76122f3ca1dbd84ca2f155347fcc302b3828b8f6e78d48d07f366055002d`. The transient Docker container was stopped and automatically removed.
- Linux Ubuntu 24.04 Docker with `--init`, pinned Mutagen 0.18.1 and the current source delta: **1984 passed, 7 skipped**, branch coverage **4445/4686 = 94.86%**, total coverage **96.86%**; runner gates passed. Real OpenSSH acceptance: **5 passed**. Static checks passed. Candidate transfer verified 45 changed files against SHA-256 manifest `66e7149ae2d8bdac8697f671699fd286815216a7605c19115387503ae9f86973`, followed by the single test correction for the simulated Windows executable lookup, verified separately before the full run. Docker evidence is local and dirty, not a hosted release receipt.
- Follow-up Windows CI runner with pinned Mutagen 0.18.1: **1988 passed, 2 skipped**, branch coverage **4452/4686 = 95.01%**, total coverage **97.03%**, all runner gates passed. Evidence is local and records a dirty tree, so it is not hosted release certification. The two skips are POSIX mode and the gated manual writer.
- The forwarding regression now exercises the renderer, planner and replacement backend through simulated CLI boundaries, including post-check and restore. The installer fixture seeds from the actual previous tag's source, checks profiles and SQLite without migrating the database during verification, and checks the baseline schema on rollback. A Linux source run using v9.5.0 → candidate → v9.5.0 passed. The Windows installer lifecycle, migration-specific backups, and rollback with a schema that actually changes remain unverified.
- Native Windows source self-tests also passed v9.5.0 (`40ef72a64e4a597eca82605e8abe6bbe2e484be5`) → current working tree → v9.5.0, using one isolated settings, connection profile, and SQLite history directory. Every stage read back the same data. The temporary source clone and profile were automatically removed. This source run does not execute the installer or prove a migration between differing historical schemas.
- A Windows PyInstaller onedir candidate built from the current working tree passed the packaged self-test and project-hook check using a profile seeded by v9.5.0 source. The v9.5.0 source self-test passed before and after the packaged candidate, with settings, connection profiles, and SQLite history verified at each stage. The temporary build, baseline clone, and profile were removed. The baseline and rollback here run from source; this is not installer lifecycle acceptance.
- Direct inspection of the v9.5.0 modules and current modules found the same schema versions for settings (1), SQLite history (5), and connection profiles (1). Thus this specific release-to-candidate cycle verifies preservation and rollback compatibility without exercising a schema-version upgrade. The separate schema-zero startup test covers an artificial migration and exact settings backup.
- The live baseline selector returned upgrade mode for the official v9.5.0 Windows setup. Its 34,956,298-byte download matched SHA-256 `9b66db826a716f86185c386a9aa02f24c38dbc9caa114223a319b70a6b61fda0` and had an MZ header; the temporary download was removed. The installer was not executed. Local Windows Sandbox and Inno Setup were unavailable; Hyper-V VM enumeration returned an authorization error.
- Source-level Windows integration now also seeds profile and history, replaces settings with a synthetic supported schema-zero file, runs the production startup preparation, checks the exact pre-migration backup and profile/history preservation, then verifies exact rollback and pre-rollback backup. This does not establish that the released installer exercised a historical schema change.
- The manual-resolution post-check refuses truncated or malformed conflict lists. The disabled reason is visible in the selected conflict and localized for Czech.
- Pending history purge retains the old log entries until the delete completes, preventing Python from reusing an evicted entry's identity for a later event. A bounded-deque regression confirms a new event stays visible and the old reference is released.
- Following the purge fix, Windows runner passed **1991 tests, 2 skips**, with **4452/4686 = 95.01%** branch coverage. Ubuntu 24.04 Docker runner passed **1986 tests, 8 skips**, with **4445/4686 = 94.86%**, plus **5 OpenSSH tests**. Static checks passed. The Linux candidate's 45 changed files matched SHA-256 manifest `9d11aff5da1e7f9ac2ab920ecaa4a8504b497220b14d5df497e406141db30a6c`; the temporary Docker container was stopped and automatically removed. These are local dirty-tree results, not release certification.
- An earlier Linux Docker run was interrupted by a Docker/WSL I/O hang and did not produce a completed receipt. The later successful run above used Docker `--init` and supersedes it.
- Confirmed the Windows rename path still has a destination-path race: `FileRenameInfoEx` replaces by name and does not condition replacement on the file identity hashed through the pinned handle. No safe atomic compare-and-replace design was proven. Kept `MANUAL_RESOLUTION_ENABLED = False` and made the reason visible in selected-conflict details, the API error, and current documentation; no test-only override was added to the public API.
- Updated the implementation inventory, acceptance traceability, and phase-3 report so they no longer describe the staged resolver as production-verified. Historical aggregate test totals are explicitly labeled as historical.
- Current targeted Windows checks: resolver and Conflict Inspector tests `73 passed, 1 skipped`; full static check script passed (Ruff, formatting, mypy on 117 source files, generated settings reference, Markdown, strict MkDocs, source/Qt checks); `git diff --check` passed.
- Current direct Windows `pytest -q`: `1986 passed, 2 skipped, 5 errors`. All five errors are the real OpenSSH integration fixture setup because this Windows host has no `sshd`. Before this UI-only safety explanation change, the audited Linux Docker run passed `1982 passed, 7 skipped`; separate OpenSSH acceptance passed `5/5` under the unprivileged `ci` account. Those Docker receipts do not include the current UI/docs-only delta.
- Still external/unverified for the current dirty candidate: hosted exact-SHA CI, release/signing credentials, native macOS/Linux desktop and physical hardware checks, live network-fault/soak acceptance, and live manual conflict resolution (intentionally disabled).
- Cleanup blocker: the task-owned temp clone `C:\Users\Adam\AppData\Local\Temp\mutaui-audit-v96-docker-78374` and generated `site/` remain because the host rejected the scoped recursive removal command. No alternate cleanup route was used. Recheck and remove them when host policy allows.

## Latest local verification

- The operator removed `site/` and the two task-owned temporary directories previously blocked by host policy. Their absence was verified on 2026-12-01; the pre-existing untracked `.local-ai-hub` files remain untouched.
- Hosted Windows Checks run 46626364747 on the later commit `b8ce21912ddbcf706b21083d282eaaeccb413fd4` passed the actual install, upgrade, rollback and uninstall step. Its log shows the previous source tag `v9.6.0` and three packaged self-tests; the workflow seeds and verifies settings, connection profiles and SQLite history around those stages. The later release workflow also passed a genuine previous-version installer upgrade, but that release step checks a marker rather than the richer profile fixture. Neither receipt establishes an upgrade between different historical schema versions, and neither certifies the current uncommitted changes.
- GitHub reported that `b8ce21912ddbcf706b21083d282eaaeccb413fd4` completed release workflow 46626399401 successfully, including its Windows, Linux and both macOS build jobs. Separate Checks run 46626364747 failed its Ubuntu job at **Build Linux AppImage and deb packages**; its Windows and security jobs passed. The browser-visible job log shows DEB creation completed, but appimagetool's download of the continuous type-2 runtime failed with HTTP 618. The release build succeeded separately. These results belong to the newer committed revision, not this dirty working tree.
- The local `origin/master` reference subsequently advanced to `b8ce21912ddbcf706b21083d282eaaeccb413fd4`. Its upstream compact-layout change also binds the initial-refresh timer to its Qt receiver. In an isolated Ubuntu WSL archive of that exact commit, the navigation and 720/900-pixel responsive checks passed **3 tests** with locked Python 3.12 dependencies. This focused result does not verify its full CI, installer, or runtime acceptance. The remote-tracking ref was read locally; the GitHub API returned a rate-limit error when current workflow status was requested.
- Current static checks passed: Ruff, formatting, mypy (120 source files), settings reference, Markdown with front matter, strict MkDocs, and source checks. A focused scan found no new secret identities in the changed files. The 720×675 Czech overview was also captured from the Windows demo and visually inspected. These are local checks; the first Markdown invocation used obsolete options and failed on front matter before the current command passed.
- After allowing the overview heading to wrap and correcting the navigation viewport assertion, the final local Windows runner passed **2053 tests, 2 skips**, with branch coverage **4635/4878 = 95.02%**. The Linux runner passed **2048 tests, 8 skips**, with branch coverage **4629/4878 = 94.90%**. Linux ran as an unprivileged user in an isolated Ubuntu WSL checkout with locked Python 3.12 dependencies and checksum-verified Mutagen 0.18.1; Windows used an isolated Mutagen data directory. Both working-tree results include the uncommitted changes, are near their respective branch thresholds, and are not hosted CI receipts.
- An earlier isolated Ubuntu WSL run failed: **2046 passed, 2 failed, 8 skipped**. `test_czech_navigation_preserves_heading_and_buttons_in_narrow_window` checked a border point one pixel left of the viewport, and `test_primary_scroll_pages_keep_actions_in_viewport[720]` found 39 pixels of horizontal overflow on the overview. Both cases passed after the changes above. A delayed refresh also logged a deleted Qt label; its cause remains unverified. These local results do not prove that the hosted failure has the same cause. The isolated copy and environment were removed automatically.
- On merged HEAD `8bb3142`, after adding uncommitted regressions for concurrent profile and ignore-preset changes, safe session creation, diagnostics, and responsive controls, the Windows CI runner passed **2053 tests, 2 skips**, with branch coverage **4636/4878 = 95.04%**. The test data and reports were isolated and temporary. This is a local working-tree result, not a hosted CI receipt. The Linux gate for these changes remains unverified.
- The checkout later advanced to merged HEAD `8bb3142a639b69368b227f2b4441a674b4a6c5ba`. Public CI run 46612730844 failed its Linux and Windows test jobs; the dependency and secret job passed. A local Windows runner on this HEAD passed 2042 tests but failed the 95% branch gate at 4627/4878 (94.85%). With additional UI regression tests in the working tree, subsequent local runs passed 2044 and 2047 tests but still failed the branch gate at 4631/4878 (94.94%) and 4630/4878 (94.92%). These results do not identify the hosted failures' precise cause; hosted job logs were unavailable without GitHub authentication. The added UI tests are not committed.
- A fresh Windows check of the resolver gate, refusal of caller overrides, disabled controller path, and Conflict Inspector passed **28 tests**. This confirms those tested paths remain closed; it does not prove a safe concurrent writer.
- The locally recorded `origin/master` now points to merge `635aa90`, two commits ahead of this audit's fixed base `1dd72baf`. Ten modified paths overlap, primarily documentation; the upstream change to `forward_configuration.py` is a docstring. This is a local remote-tracking observation, not a fresh remote fetch. Integrating or validating against that newer base remains separate work; the current results apply to the fixed base and working-tree changes described here.
- A local negative check rejected separately changing the theme, removing the profile file, and deleting history entries; it passed after the test closed its SQLite connection, and its temporary profiles were removed. The first attempt observed the same rejections but failed cleanup because its test connection remained open. After process exit, the host rejected scoped recursive removal of `C:\Users\Adam\AppData\Local\Temp\mutaui-profile-negative-57e1u2vz` as blocked by policy, so that task-owned directory also remains.
- Acceptance-report tests passed on Ubuntu WSL with `MUTAGEN_BINARY` removed from the environment: **21 passed**, including both cases of the reported portability regression. The regression test mocks executable discovery, so it verifies platform isolation, not a real Mutagen installation.
- The latest complete Windows runner passed **2010 tests, 2 skips**, with branch coverage **4454/4686 = 95.05%**. The Linux Docker runner passed **2005 tests, 8 skips**, with branch coverage **4447/4686 = 94.90%**. These precede only this documentation update and the secret baseline line-number refresh; they are local dirty-tree results, not hosted CI receipts.
- Pinned dependency exports match; `pip-audit` found no known vulnerabilities; yamllint and actionlint passed; the synthetic credential was rejected. Linux `detect-secrets` passed for tracked and new files after preserving all 17 reviewed finding identities and updating one shifted line number. The baseline was staged only in the temporary isolated container for the check.
