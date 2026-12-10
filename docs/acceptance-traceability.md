# Verification evidence and traceability

This page separates implementation, automated execution, packaged checks, and native/manual acceptance. A test file or old `Verified` cell does not establish that the current commit passed. The [implementation map](implementation-inventory.md) identifies modules and regression tests; [testing](developer/testing.md) explains how to run the current gates.

## Current release baseline: v9.8.0

GitHub was checked on **2026-12-10**, before source commit `14718ff`.
The [latest release](https://github.com/Harfusha/MutaUI/releases/latest) was
`v9.8.0`, tag SHA `97257f0a006da6d51db4d468fb35ac791e6e1810`. At source
checkpoint `14718ff`, local `git rev-list` counted 277 commits beyond the
release tag. The exact compare endpoint was last checked at parent `2dd88b4`;
no hosted CI is recorded for `14718ff`. Later documentation-only commits do
not alter its code evidence. Current source remains separate from the published
v9.8.0 release.

| Evidence | Result | Scope |
| --- | --- | --- |
| [Verified cross-platform release, run 47202634119](https://github.com/Harfusha/MutaUI/actions/runs/47202634119) | Success, 2026-12-03 | Source security, Windows, Ubuntu 24.04, macOS ARM64, macOS Intel, canonical four-target coverage, and publish job on the exact tag SHA |
| [Published v9.8.0](https://github.com/Harfusha/MutaUI/releases/tag/v9.8.0) | Published 2026-12-03 | 16 uploaded assets: Windows installer/portable/single-file builds, Linux AppImage/deb, both macOS DMGs, SBOMs, license files, notices, and SHA256SUMS |
| [Post-release master checks, run 48401368123](https://github.com/Harfusha/MutaUI/actions/runs/48401368123) | Success, attempt 2, 2026-12-09 | Exact `master` SHA `7d49ca0`; Linux, macOS ARM/Intel, security checks, and Windows passed. The first Windows attempt hit exit `3221225477` in the rollback-baseline self-test after its success marker; the targeted Windows rerun passed the full test suite (3,952 passed, 84 skipped) and packaged install/upgrade/rollback checks. |
| [Post-release health checks, run 48430872862](https://github.com/Harfusha/MutaUI/actions/runs/48430872862) | Success | Exact source SHA `1bb7d6136cd6c6d289708b8e642b5f2c752ea3d5`; Windows, Ubuntu 24.04, macOS ARM64, macOS Intel, dependency/workflow/YAML/secret checks, and canonical four-target coverage. |
| [Post-release localization checks, run 48500428229](https://github.com/Harfusha/MutaUI/actions/runs/48500428229) | Success | Exact source SHA `c3b090c5757a729316ed2238ccfb8dcd42161cff`. Windows, Ubuntu 24.04, macOS ARM64, macOS Intel, dependency/workflow/YAML/secret checks, and canonical four-target coverage. The verified aggregate reports 97.53% combined and 95.87% branch coverage (7,522/7,846 branches). |
| [Latest hosted checks before installer fix, run 48540005547](https://github.com/Harfusha/MutaUI/actions/runs/48540005547) | Success, 2026-12-10 | Exact source SHA `2dd88b4004e24efbacba811802b0bfa0a18400e3`; Windows, Ubuntu 24.04, macOS 15 Intel/ARM, dependency/workflow/YAML/secret checks, and canonical four-target coverage. |

The first two rows verify the defined hosted release gates for the tagged SHA. The post-release rows apply to their individual source commits. The v9.8.0 tag and assets are unchanged. These checks do not establish native desktop accessibility, every Linux distribution/file-manager combination, long-run performance, independent privacy review, or safe manual conflict writes. Distribution is unsigned and the workflow does not perform Apple notarization.

Installer opt-in fix at
[`14718ff`](https://github.com/Harfusha/MutaUI/commit/14718ff) sets the Inno
Setup post-install launch checkbox to unchecked. The focused
packaging module passed 12 tests. The full Windows run reported 3,982 passed,
118 skipped, one D-Bus test failure (`dbus-run-session` unavailable), five SSH
fixture setup errors (OpenSSH tools unavailable), and one warning. At that test
checkpoint, no updated installer had been built; these results are local only.

Updated local candidate built from source checkpoint `6b1f439` (code fix
`14718ff`) with Python 3.12.10, PyInstaller 6.22.3, and CI-pinned Inno Setup
6.3.3. Product version is 9.8.0; the installer is unsigned, 35,067,945 bytes,
SHA-256 `841a2dae5cfff341cf56758e0bfc47745a9bdb926dcfa9096031c59a4aea87bc`.
Packaged version verification, clean-shutdown self-test, and crash-recovery
self-test passed. Interactive install/navigation/uninstall remains unverified
pending exact-candidate approval.

The published v9.8.0 AppImage passed its bundled Qt offscreen self-test under a clean unprivileged user in Debian 13.7 Docker with networking disabled. Before opting in, the user data directory contained no file-manager hooks. The packaged CLI registered Nautilus, Nemo, and Dolphin hooks, preserved their bytes on a second installation, refused to remove any managed file after a local edit to the Nemo script, and removed the hooks after the original bytes were restored. The [release SHA-256 manifest](https://github.com/Harfusha/MutaUI/releases/download/v9.8.0/SHA256SUMS.txt) matched the AppImage (`040300d03edf4187d7a1d98eeabce3f76676338ca50902fc4e580ea4864ba094`). The container used extraction mode. A separate clean-user test of the same AppImage in Nemo 6.4.5 on Debian 13 used Xvfb/X11. Nemo exposed the action through AT-SPI. Mouse activation and AT-SPI activation each launched the packaged Qt window with the exact selected folder, including its space, passed to `--open-folder`. Nautilus 48.3 on Debian 13 also showed the action under Scripts > MutaUI. Clicking it opened the packaged Qt window and preserved spaces and non-ASCII characters in the selected folder argument. Dolphin 25.04.3 on Debian 13 rejected the released service menu escapes for an AppImage path containing a dollar sign, quotes, and a percent sign. The corrected service menu generated from the source checkout launched the same v9.8.0 AppImage and passed the exact selected folder. With two folders selected the preceding source menu launched once per path. The current menu hides that action for multiple folders and still launches for one. FUSE launch and packaged screen-reader output remain open.

For the post-release navigator focus fix against `692badf`, the source demo ran in Debian 13 with Qt 6.8.3, Xvfb/X11, Orca 48.1, and Speech Dispatcher 0.12.0. After Ctrl+K and Enter, Alt+D focused the selected session details. Orca sent the localized heading and the exact selected session name to the synthesizer in all four Sync/Forwarding and EN/CS combinations. This checks one Linux keyboard and screen-reader flow. Physical audio and the rest of the screen-reader acceptance remain open.

Wayland launch used Weston 14.0.2 with software rendering in isolated containers. The SHA-verified published v9.8.0 AppImage passed its self-test in extraction mode on Ubuntu 26.04.1. The compositor configured the application window and received its rendered buffer. On Debian 13, exact source revision `f4852a96b83f174df291af615529f32b9075ce26` used the Qt Wayland backend with Weston nested under Xvfb. Keyboard input through that compositor selected a Sync session and a Forwarding session via Ctrl+K and Enter. Alt+D moved focus to the details of each selected session.

On `c3b090c5757a729316ed2238ccfb8dcd42161cff`, the Qt 6.8.3 demo ran as a Wayland client in Weston 14.0.2 nested under Xvfb on Debian 13. Ctrl+K and Enter selected Sync and Forwarding sessions in EN and CS. Alt+D exposed the focused detail through AT-SPI. Orca 48.1 in the outer X11 session sent the localized heading and exact session name to Speech Dispatcher 0.12.0 in all four cases. The fixture used the ALSA null sink. Physical output, tray integration, and other compositor setups remain open.

On `ce9cfc43d4fbd34c69e802fc5ce092a255e6ef53`, Debian 13 ran Qt 6.8.3 and Orca 48.1 in a headless Mutter 48.7 Wayland session with a 1280×900 virtual monitor and no outer X11 session. Orca used Mutter's internal XWayland display for its keyboard map. Mutter's isolated RemoteDesktop keyboard sent Ctrl+K, session names, Enter, and Alt+D to the native Wayland demo window. Orca received the focused detail through AT-SPI and sent the localized heading and exact session name to Speech Dispatcher 0.12.0 in all four Sync/Forwarding and EN/CS combinations. The audio sink was ALSA null. Physical audio and installed desktop sessions remain open.

On isolated Ubuntu 26.04.1, the SHA-verified published `.deb` packages installed v9.7.0 and upgraded it in place to v9.8.0. The v9.8.0 launcher opened its normal Czech window in Weston. The Czech language setting, dark theme, two synthetic connection profiles, and three SQLite history events survived the upgrade and purge. Purge removed the system launcher and installed binary. The original v9.8.0 special `--self-test` failed with the Czech profile while simulating typed project-hook confirmation. The source self-test now understands the localized prompt and checks the denial and stale-preview messages in either language. The published v9.8.0 package is unchanged.

### Linux suspend in v9.8.0 and repaired source

The checksum-verified published v9.8.0 AppImage subscribed to the logind `PrepareForSleep` signal in isolated Debian 13. The extracted AppRun exited with SIGSEGV after a valid boolean sleep notification on the private D-Bus. On `a7e349bcf43821f8e3bad2a9265d39432fa87cc9`, native Qt 6.8.3 received both sleep and wake on a private D-Bus. The check verified the recovery grace and its expiry, rejection of the wrong sender, object path or payload type, monitor teardown, and delivery through normal application startup. The published AppImage remains v9.8.0. A fixture service supplied the power notifications.

The [CI AppImage](https://github.com/Harfusha/MutaUI/actions/runs/48512477205/artifacts/16387238134) from `3aed6e15194174198e9d1878ab63f05ecc051c82` also passed the packaged probe. Its SHA-256 was `3d0308d1c7ac3706e085838c7296543d84959500e492464b2855a99bfc46c94f`. In Debian 13 Docker with offscreen Qt, AppRun subscribed and stayed running through both boolean signals. Its separate packaged self-test exited with code 0. The private D-Bus fixture supplied both notifications without suspending the host.

### Candidate desktop checks

The [AppImage from f8a8e83](https://github.com/Harfusha/MutaUI/actions/runs/48525464882/artifacts/16397325383) passed a live file-manager check in Nemo 6.4.5 on Debian 13 Docker with X11. Nemo passed the exact folder path with spaces and Czech diacritics. Qt's accessibility tree showed the matching live Mutagen 0.18.1 session selected. Choosing two folders left the app closed. The clean fixture initially lacked three Qt XCB libraries. Adding them let the unchanged AppImage run. A separate staged launch passed the X11 self-test with the three libraries beside the bundled Qt libraries and the corresponding system packages removed.

The [rebuilt AppImage from aa649b3](https://github.com/Harfusha/MutaUI/actions/runs/48531571005/artifacts/16399053818) passed the packaged X11 self-test under Xvfb on Ubuntu 26.04 Docker with network disabled and the three system XCB helpers removed. The exact AppImage contained all three helper libraries and their copyright notices. The loader resolved all three inside the extracted bundle, and the self-test logged its success marker. FUSE launch remains open.

The [Windows installer from f8a8e83](https://github.com/Harfusha/MutaUI/actions/runs/48525464882/artifacts/16398331151) passed checksum verification and completed interactive setup in a disposable install directory. Windows registered version 9.8.0 and the Start menu shortcut pointed to the tested executable. The installed demo opened a session through keyboard navigation. The demo profile sentinel was unchanged, and uninstall removed the executable, shortcut, and exact registration. Installed Narrator speech verification remains open.

### macOS startup in the v9.8.0 source

On source `7572b0d70022c00f68a839fdd7d28a980c16091b`, the native AppKit regression failed on [Intel](https://github.com/Harfusha/MutaUI/actions/runs/48517152804/job/149050097405) and [Apple Silicon](https://github.com/Harfusha/MutaUI/actions/runs/48517152804/job/149050096483). The observer raised an exception before registration because Python's superclass lookup could not call the Objective-C initializer. The v9.8.0 source tag contains the same observer and calls it during normal application startup.

The fix uses the native default initializer and registers the observer after successful construction. The macOS packaged self-test now checks observer setup and teardown. Verification of the repaired package and physical sleep and wake remains open.

## Historical release baseline: v9.6.0

Checked against GitHub on **2026-12-01**. The baseline is commit [`1dd72baff4d80a7a7205d5be80b6ed96cc7bbfc8`](https://github.com/Harfusha/MutaUI/commit/1dd72baff4d80a7a7205d5be80b6ed96cc7bbfc8), the source revision used by the following completed workflows. These results apply to that revision, not automatically to later documentation or code changes.

| Evidence | Result | Scope |
| --- | --- | --- |
| [Checks, run 46508098819](https://github.com/Harfusha/MutaUI/actions/runs/46508098819) | Success, 2026-11-30 | Ordinary repository checks on the baseline SHA |
| [Release, run 46509536980](https://github.com/Harfusha/MutaUI/actions/runs/46509536980) | Success, attempt 1, 2026-11-30 | Source security job, Windows, Ubuntu 24.04, macOS ARM64, macOS Intel, and publish job |
| [Published v9.6.0](https://github.com/Harfusha/MutaUI/releases/tag/v9.6.0) | Published 2026-11-30 | Windows installer/portable ZIP/single-file EXE, Linux AppImage/deb, both macOS DMGs, SBOMs, license files, and checksums |

The release job records are available individually for [Windows](https://github.com/Harfusha/MutaUI/actions/runs/46509536980/job/142169482616), [Ubuntu](https://github.com/Harfusha/MutaUI/actions/runs/46509536980/job/142169482406), [macOS ARM64](https://github.com/Harfusha/MutaUI/actions/runs/46509536980/job/142169482444), and [macOS Intel](https://github.com/Harfusha/MutaUI/actions/runs/46509536980/job/142169482458). The macOS workflow is no longer merely a proposed matrix: both jobs completed and both DMGs are published for this version.

The release is unsigned; the workflow does not perform Apple notarization. A successful package build/self-test is not evidence of code-signing identity, Gatekeeper approval, accessibility, or every supported user's desktop configuration. See [compatibility](reference/compatibility-matrix.md) and [build/release](developer/build-and-release.md).

## Check a new candidate

1. Identify its exact commit and whether local edits are present. Do not relabel an older receipt with a newer SHA.
2. Inspect the matching [Checks workflow](https://github.com/Harfusha/MutaUI/actions/workflows/ci.yml), including the jobs and uploaded artifacts. Ordinary PR checks and release checks cover Windows, Ubuntu, macOS ARM64 and macOS Intel.
3. Read the run's `test-results/pytest.xml`, `test-results/coverage.xml`, raw coverage database, `test-results/evidence.json`, and generated acceptance report. The current schema 3 binds the source SHA, run ID, run attempt, native target, configuration/source hashes and artifact digests. `scripts/ci/run_tests.py` checks failures, coverage, and the exact platform-approved skip set; unexpected missing-CLI skips do not satisfy CI. Historical runs predating this schema retain their original evidence format and cannot establish the new aggregation gate.
4. For the current CI policy, inspect the separate `coverage-union` job and `aggregate-evidence.json`. It must combine actual raw arc databases from Windows x64, Linux x64 and both macOS architectures from the same SHA/workflow run, record the selected complete attempt for each target, then pass 95% combined and 95% branch coverage over all canonical sources. Its existence in the workflow is a requirement, not a new execution receipt. See [the coverage policy](TESTING.md#native-coverage-views-and-canonical-aggregation) for the bounded platform views, provenance checks and retry rules.
5. Treat packaged self-test and crash-recovery receipts as evidence for those binaries. Project-hook consent in `--self-test` uses a non-executing executor; it is distinct from real Mutagen and OpenSSH integration.
6. Record native/manual results separately with the OS, architecture, artifact, scenario, and outcome. A container or offscreen capture does not establish a physical desktop result.

Generate a fresh report from current test artifacts with `python scripts/ci/generate_acceptance_report.py --output test-results/acceptance.md`. In GitHub Actions, the report validates checkout/run/artifact provenance; locally it labels evidence local-only and refuses a passing status for a dirty checkout. Keep local input artifacts tied to their actual test run. Do not overwrite an archived report to make it look current.

## Where each kind of evidence comes from

| Concern | Implementation/test entry points | What still needs scenario-specific evidence |
| --- | --- | --- |
| Setup, dependencies, documentation | `pyproject.toml`, `uv.lock`, `scripts/ci/run_static_checks.py`, `scripts/check_dependency_exports.py` | Clean-user walkthrough on the target OS |
| Real native session behavior | `tests/test_mutagen_integration.py`, `tests/support/mutagen_daemon.py` | Additional Mutagen versions, endpoint types, and real network failure cases |
| SSH and SFTP boundaries | `tests/test_ssh_profiles.py`, `tests/test_remote_inspector.py`, `integration/ssh/test_host_key_acceptance.py` | Operator-owned remote topology, latency, and platform combinations |
| Changes and recovery | `tests/test_replacement.py`, `tests/test_forward_configuration_replacement.py`, `tests/test_concurrency_and_conflict_safety.py` | Native fault scenarios outside the recorded automated fixture coverage |
| Manual conflict resolution prototype | `tests/test_conflict_resolver.py`, `tests/test_manual_conflict_resolution_ui.py` | Writes stay disabled on every platform until concurrent replacement is proven safe |
| Packages and upgrade | `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `packaging/`, `scripts/run_self_test.py` | User desktop, launcher, file-manager, and retained-data walkthroughs |
| UI and localization | `tests/test_ui_preferences.py`, `tests/test_mainwindow_flows.py`, `scripts/capture_ui_matrix.py` | Keyboard use, assistive technology, actual scaling/monitor configurations |
| Diagnostics and privacy | `tests/test_insights.py`, `tests/test_session_doctor.py`, `tests/test_session_health_observer.py` | Independent export review and sanitized real incident comparison |
| Performance and long-run behavior | `benchmarks/session_table_benchmark.py`, `tests/test_tray_idle_metrics.py`, `tests/test_worker_lifecycle.py` | Reference hardware, visible-window measurements, and soak runs |

Paths in this table are repository-relative. Their presence describes the coverage structure, not a new execution receipt. Remaining validation areas are summarized in the [roadmap](roadmap.md).

## Historical evidence

Older E/PR/AC/F2/F3 matrices and test counts are retained in [Git history](https://github.com/Harfusha/MutaUI/blob/1dd72baff4d80a7a7205d5be80b6ed96cc7bbfc8/docs/acceptance-traceability.md) and the [historical archive](history.md). Their claims that all gates were complete, that macOS had no runner, or that signing secrets were mandatory must be read in their original context. They are not current release authorization or instructions for this checkout.

The repository's [historical 2026-11-30-mutagenapp-audit-remediation.md](https://github.com/Harfusha/MutaUI/blob/6c9f2a0135003c6f15497b3cea03438abefb8564/docs/superpowers/plans/2026-11-30-mutagenapp-audit-remediation.md) records the manual-write gate and its dated local evidence.
