# Runtime and integration testing

Use the locked Python 3.12 environment from [build and release](developer/build-and-release.md). All commands below run from the repository root. Tests that invoke Mutagen create disposable local endpoints and isolated daemon data; they must not use a normal user's session database.

## Static checks and full test suite

For routine source work, run focused tests and applicable static checks first. A source checkpoint can preserve unfinished changes without claiming release readiness. Use the complete native runner and distribution/hardware checks below for their corresponding acceptance claims; these gates are unchanged.

```sh
uv run --locked python scripts/ci/run_static_checks.py
```

This runs Ruff lint/format checks, mypy, generated settings-reference validation, Markdown, strict MkDocs and source checks. Dependency exports, dependency/secret scanning and workflow linting run in the separate security job; see [static security checks](security/static-analysis.md).

For the full test runner, install the pinned Mutagen CLI used by CI and select its executable. On Linux/macOS:

```sh
bash scripts/install-mutagen-test-cli.sh
export MUTAGEN_BINARY="${RUNNER_TEMP:-${TMPDIR:-/tmp}}/mutagen-test-cli/mutagen"
export QT_QPA_PLATFORM=offscreen
uv run --locked python scripts/ci/run_tests.py
```

The installer defaults to Mutagen 0.18.1 and verifies the upstream archive checksum. Outside GitHub Actions, its child shell cannot set the parent shell's environment, which is why the explicit `MUTAGEN_BINARY` assignment is needed.

On Windows PowerShell:

```powershell
./scripts/install-mutagen-test-cli.ps1
$env:QT_QPA_PLATFORM = "offscreen"
uv run --locked python scripts/ci/run_tests.py
```

The PowerShell installer sets `MUTAGEN_BINARY` and `PATH` in the current process. You can instead set `MUTAGEN_BINARY` to an already installed executable.

The runner writes JUnit and coverage diagnostics under `test-results/`. A successful complete run also writes commit-bound evidence. It enforces the exact platform skip allowlist in `scripts/ci/validate_junit.py`, 95% combined coverage from `pyproject.toml`, and branch coverage of at least 95% on Windows or 94.8% on POSIX. Missing Mutagen can cause direct pytest runs to skip integration tests; that is not a successful full CI-equivalent run. CI rejects subset arguments, skip/threshold overrides and environment-injected pytest/coverage options before starting pytest. Local diagnostic subsets never produce complete-suite evidence.

## Native coverage views and canonical aggregation

Coverage collection always records raw branches. The canonical `pyproject.toml` keeps its 95% combined threshold and existing standard exclusions; it does not interpret native-body markers. Both final platform reports and the canonical aggregate analyse the complete configured source inventory, including zero hits for named modules that pytest-cov did not import. `coverage.pytest.xml` is only the preliminary plugin report.

The platform view adds exclusions only for explicitly reviewed foreign native function bodies in `scripts/ci/native_coverage.json`. Its scope is 25 explicit bodies: 18 WinAPI/ACL primitives, two Win32 filesystem backends, three Linux capability backends and two shared Linux/macOS filesystem backends. Each entry names one source file and function, supported native platforms, a review reason and an AST digest. A matching `# mutaui-native-body:` comment must be a real comment token on that function's header. Unknown, duplicate, misplaced or changed markers fail validation. An implementation change requires reviewing its manifest entry. Entire files, path globs, common serialization, data validation and mixed install/recovery orchestration cannot be added as incidental exclusions. Classification follows the actual native interface and implementation, never a filename or a desired percentage. Every native body's guards, cleanup, error and persistence-barrier branches remain measured on its own platforms and in the canonical union.

| Explicit native boundary | Native platforms that keep the entire body measured | Foreign platform views that add its exclusion |
| --- | --- | --- |
| 18 WinAPI/ACL primitives and the two Win32 replacement/quarantine backends | Windows | Linux and macOS |
| `_journal_directory`, `_linux_link_open_file`, `_linux_restore_quarantined` | Linux | Windows and macOS |
| `_open_posix_directory_chain`, `_posix_rename_no_replace` | Linux and macOS | Windows |

The Linux boundaries acquire or restore kernel file-descriptor capabilities using pinned directory/file identity, `dir_fd`, private ownership/mode checks, directory fsync and descriptor-bound `linkat`. The shared POSIX boundaries pin directory chains or call `renameat2`/`renameatx_np`; both Linux and macOS measure the whole shared implementation. Windows therefore excludes exactly the five reviewed foreign bodies, while retaining all 20 Windows bodies. Linux excludes the 20 Windows bodies; macOS excludes those 20 plus the three Linux-only bodies. `_posix_extended_attributes`, `_file_evidence_posix`, `_posix_quarantine_install`, record parsing/validation and public journal install/recovery orchestration remain measured on every platform.

The added ACL setter is limited to native descriptor control, `NtSetSecurityObject`, status translation and exact descriptor readback for one held Windows handle. Its caller's private-proposal authorization, restoration decisions and journal movement checkpoints remain measured common code.

| Artifact in `test-results/` | Meaning |
| --- | --- |
| `pytest.xml` | Executed test cases, checked against the exact native skip policy |
| `coverage-data.sqlite` | Original coverage.py arc data with a static SHA/run/attempt/target context |
| `coverage.platform.toml` | Derived view; canonical thresholds and source list remain unchanged |
| `coverage.pytest.xml` | Preliminary pytest-cov diagnostic, which may omit unimported named modules |
| `coverage.xml` | Authoritative platform view over the complete source inventory |
| `coverage.raw.xml` | Canonical per-platform diagnostic with no added native exclusions |
| `evidence.json` | Schema 3 provenance, emitted only after the complete platform gates pass |

Schema 3 binds the exact checkout SHA, clean working tree, GitHub run ID and run attempt, native OS/architecture, Python and coverage versions, source inventory, policy/lockfile hashes, report counters and artifact digests. Reports are recomputed from raw arcs before evidence is accepted. Local observations and older manifest schemas cannot establish native CI acceptance. Artifact hashes prevent accidental mixing or corruption; they are not an independent cryptographic attestation against a workflow that has itself been maliciously changed.

Both PR CI and release CI run `coverage-union` after their four native targets: Windows x64, Linux x64, macOS ARM64 and macOS x64. It selects the latest complete bundle for each target from the same SHA and workflow run, and verifies that the attempt recorded in each bundle matches its artifact name. Each selected target attempt is recorded in the aggregate manifest. It validates all native platform gates again, unions actual `CoverageData` arcs, then generates a canonical report with no added native exclusions. This final gate requires **at least 95% combined and 95% branch coverage**. XML percentages are never averaged. Missing targets, duplicate target attempts, mixed runs, changed source/configuration, non-branch data or altered artifacts fail closed. Release publication depends on this job as well as the existing build/security jobs.

Download directories and aggregate outputs live under `test-results/`, which is already ignored by Git. Artifact names include the target and run attempt. GitHub only downloads artifacts from the current workflow run; the aggregator accepts earlier attempts from that run, validates each against its artifact name and exact SHA/run, and chooses the latest complete attempt per target. A failed job may upload raw diagnostics, but an absent success manifest remains a failed completeness check. `aggregate-evidence.json` is written only after the canonical union passes; a stale success file is removed before a new aggregation starts.

To inspect a raw dataset collected with this policy locally:

```sh
uv run --locked python scripts/ci/coverage_policy.py test-results/coverage-data.sqlite --target linux-x64 --output test-results/coverage.diagnostic.xml
```

This command reports a diagnostic view and cannot create CI success evidence. To verify four downloaded bundles from a clean checkout of their exact commit:

```sh
uv run --locked python scripts/ci/aggregate_coverage.py test-results/native-inputs --commit EXACT_40_CHARACTER_SHA --run-id RUN_ID --run-attempt ATTEMPT --output test-results/aggregate
```

The aggregation protocol is regression-tested with real coverage.py arc databases from small portable fixtures. Those fixtures establish reporting/identity behavior; they do not simulate or certify WinAPI, AppKit, an installer or native GUI behavior. Native acceptance still requires the actual corresponding runners.

## Isolated local Mutagen integration

`tests/test_mutagen_integration.py` exercises a real local Mutagen CLI. With the environment above, a focused run is:

```sh
uv run --locked python -m pytest -q tests/test_mutagen_integration.py
```

The suite covers local sync, daemon responsiveness and process count while refreshes are queued, application exit/restart without stopping the daemon, reading an existing session, Safe JSON export, ignore ordering, inherited global defaults, forwarding failures and native project hooks. Native conflict write/flush verification is a Windows-specific test; the platform skip policy records this distinction.

Each fixture sets `MUTAGEN_DATA_DIRECTORY` to its own temporary location and cleans up its sessions and daemon. The full runner uses a short temporary test root on POSIX to stay within Unix socket path-length limits. If a focused integration test encounters a daemon socket-path error, use a fresh short `--basetemp` directory; pytest owns and clears that directory.

## Linux D-Bus acceptance

Run the logind regression with `uv run --locked python -m pytest -q integration/linux --tb=short`. Install the distribution package that provides `dbus-run-session` (`dbus-daemon` on Ubuntu and Debian). A private bus delivers synthetic sleep and wake notifications through the production Qt adapter. CI and the Linux release job run this check.

On macOS, run `uv run --locked python -m pytest -q integration/macos --tb=short`. AppKit's workspace notification center delivers synthetic device sleep and wake to the production observer. The test also checks that screen sleep is ignored and that stopping the monitor removes its observer. Both macOS CI architectures and release tests run it. Physical power, display and accessibility behavior require hardware acceptance.

## Accessibility announcement checks

`uv run --locked python -m pytest -q tests/test_empty_state_truthfulness.py` checks that a visible session-empty heading requests one polite Qt announcement when its localized text changes. EN/CZ cases also check that hidden views and unchanged text do not announce, and that the heading's accessible name still comes from its visible text. This verifies Qt event dispatch only; NVDA, JAWS, VoiceOver and native OS behavior remain hardware acceptance.

## Real OpenSSH acceptance

Linux PR CI installs OpenSSH server/client tools and runs:

```sh
uv run --locked python -m pytest -q integration/ssh --tb=short
```

This suite starts its own loopback OpenSSH server, creates temporary client and host keys, and uses fixture-owned configuration and known-hosts files. It checks wrong/changed host-key rejection, acceptance of a pinned key, recovery after a server interruption and SFTP inspection/audit behavior. It does not need an external host or personal credentials. Run it as a normal user with `sshd`, `ssh` and `ssh-keygen` installed; Linux CI prepares `/run/sshd`.

For end-to-end Mutagen recovery, use a disposable SSH peer, keys, pinned host file, and a dedicated `MUTAGEN_DATA_DIRECTORY`. Select a fixture-owned SSH client configuration for the daemon and set `MUTAGEN_CONTROL_CONFIG_DIR` to a separate test profile before opening MutaUI. For a container peer on a Windows host, publish the SSH port on loopback. See the [Mutagen SSH transport guide](https://mutagen.io/documentation/transports/ssh/) for client selection.

Create a `two-way-safe` sync and a loopback TCP forwarding session. Record both native session IDs, interrupt the SSH server and its active connections, then restore it. Check that a new file matches across endpoints by SHA-256, a TCP request receives the expected response, and both original IDs remain. Distinguish a local container peer from an external host when recording results. Use the same isolated daemon for any desktop checks, then stop its sessions and daemon and remove the disposable peer and keys.

## Packaged application

Run a built executable's self-test with the helper, which requires both the explicit success marker and a normal process exit with status zero, and reports its diagnostic log. A marker followed by a crash or a shutdown timeout is a failure:

```sh
uv run --locked python scripts/run_self_test.py dist-fast/MutagenControl/MutagenControl.exe --require-project-hooks
```

For `run_self_test.py`, use the matching executable path on Linux/macOS. The self-test renders demo pages and server groups, then exercises native-project hook consent with a non-executing fake executor. It does not connect to a real Mutagen daemon.

The separate packaged crash-recovery helper is **Windows-only**, as in CI. It sets an isolated Windows application-data directory and MutaUI profile for the packaged process, even if the caller has set `MUTAGEN_CONTROL_CONFIG_DIR`. It interrupts a fixture during a SQLite WAL transaction and verifies settings and history recovery:

```powershell
uv run --locked python scripts/run_crash_recovery_self_test.py --executable dist-fast/MutagenControl/MutagenControl.exe
```

Run this helper only with Windows packages. Its fixture follows the Windows application-data layout.

Regular PR CI checks packages on Windows, Linux, and both macOS architectures; the manually dispatched Windows build checks both onedir and onefile EXEs. Tagged releases build and test all four platform targets. These runs are separate from manual desktop, installer and accessibility walkthroughs. See [build and release](developer/build-and-release.md) and the [acceptance record](acceptance-traceability.md).

## Long-running packaged acceptance

Run the 8-, 24- and 72-hour stages on the target reference hardware. Before
starting, record the candidate commit and package hashes, OS and hardware,
Mutagen CLI version and hash, test duration, refresh intervals and the
resource budgets used for the decision. Use a disposable application profile,
Mutagen daemon and two local endpoints. Establish successful synchronization
before starting the timed stage.

At each checkpoint, record process identity and start time, the exact native
session ID, both endpoint connection states, app and daemon resources, and
the SQLite and WAL sizes. Write a new fixture marker and compare its SHA-256
on both endpoints. Keep wall-clock timestamps for correlating system events
and monotonic elapsed time for measuring the run. Record failures or restarts
with the last observed checkpoint and preserve the original logs and database.

At the end, close the app normally and stop the isolated daemon. Verify exit
codes and that their owned subprocesses have exited. Compare all marker
hashes. Check SQLite integrity and the timing of persisted samples on a copy
of the database with its sidecars. Record actual sample gaps, CPU and memory
observations and database growth against the original budgets. A passing
receipt requires the full elapsed duration and these terminal checks.

## Qt and visual checks

Runtime dependencies pin `PySide6-Essentials==6.8.3` in `pyproject.toml`; this includes the QtCore, QtGui, QtWidgets and QtNetwork modules used by the application. Changing Qt requires rechecking frozen application startup on the target platforms.

Use the [visual QA workflow](ui-visual-qa.md) for screenshots. Rendering images and passing offscreen smoke tests establish that the UI can be built; inspect actual images and native interactions before claiming visual or accessibility acceptance.

Run `uv run --locked python -m pytest -q tests/test_ui_preferences.py::test_czech_text_catalog_preserves_named_format_fields` to verify every Czech text-catalog template retains the English template's named format fields and their occurrence counts.

Run `uv run --locked python -m pytest -q tests/test_ui_formatting.py` to check EN/CZ session-detail rows, including distinct empty-list and missing-value fallbacks, and preservation of escaped values.

Run `uv run --locked python -m pytest -q tests/test_logging_controller.py tests/test_ui_preferences.py::test_action_history_export_privacy_tooltip_is_localized` to check that Action History translates recognized application events only for display, preserves original text in SQLite and `.txt` export, and localizes the raw-export privacy warning in English and Czech.
