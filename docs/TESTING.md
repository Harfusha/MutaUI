# Runtime and integration testing

Use the locked Python 3.12 environment from [build and release](developer/build-and-release.md). All commands below run from the repository root. Tests that invoke Mutagen create disposable local endpoints and isolated daemon data; they must not use a normal user's session database.

## Static checks and full test suite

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

The runner writes JUnit, coverage and commit-bound evidence. It enforces the exact platform skip allowlist in `scripts/ci/validate_junit.py`, 95% combined coverage from `pyproject.toml`, and branch coverage of at least 95% on Windows or 94.8% on POSIX. Missing Mutagen can cause direct pytest runs to skip integration tests; that is not a successful full CI-equivalent run. Do not use `--allow-skipped` or lower coverage thresholds to present an incomplete run as passing.

## Isolated local Mutagen integration

`tests/test_mutagen_integration.py` exercises a real local Mutagen CLI. With the environment above, a focused run is:

```sh
uv run --locked python -m pytest -q tests/test_mutagen_integration.py
```

The suite covers local sync, daemon responsiveness and process count while refreshes are queued, application exit/restart without stopping the daemon, reading an existing session, Safe JSON export, ignore ordering, inherited global defaults, forwarding failures and native project hooks. Native conflict write/flush verification is a Windows-specific test; the platform skip policy records this distinction.

Each fixture sets `MUTAGEN_DATA_DIRECTORY` to its own temporary location and cleans up its sessions and daemon. The full runner uses a short temporary test root on POSIX to stay within Unix socket path-length limits. If a focused integration test encounters a daemon socket-path error, use a fresh short `--basetemp` directory; pytest owns and clears that directory.

## Real OpenSSH acceptance

Linux PR CI installs OpenSSH server/client tools and runs:

```sh
uv run --locked python -m pytest -q integration/ssh --tb=short
```

This suite starts its own loopback OpenSSH server, creates temporary client and host keys, and uses fixture-owned configuration and known-hosts files. It checks wrong/changed host-key rejection, acceptance of a pinned key, recovery after a server interruption and SFTP inspection/audit behavior. It does not need an external host or personal credentials. Run it as a normal user with `sshd`, `ssh` and `ssh-keygen` installed; Linux CI prepares `/run/sshd`.

This verifies the application's SSH/SFTP integration. End-to-end Mutagen recovery against a real remote host is separate: use a disposable account/path and a `two-way-safe` session, interrupt the endpoint, restore it and verify a new marker transfers. Record the host/platform and result without sharing credentials.

## Packaged application

Run a built executable's self-test with the helper, which requires both the explicit success marker and a normal process exit with status zero, and reports its diagnostic log. A marker followed by a crash or a shutdown timeout is a failure:

```sh
uv run --locked python scripts/run_self_test.py dist-fast/MutagenControl/MutagenControl.exe --require-project-hooks
```

For `run_self_test.py`, use the matching executable path on Linux/macOS. The self-test renders demo pages and server groups, then exercises native-project hook consent with a non-executing fake executor. It does not connect to a real Mutagen daemon.

The separate packaged crash-recovery helper is **Windows-only**, as in CI. It isolates the Windows application-data profile, interrupts a fixture during a SQLite WAL transaction, and verifies recovery in the packaged app:

```powershell
uv run --locked python scripts/run_crash_recovery_self_test.py --executable dist-fast/MutagenControl/MutagenControl.exe
```

Do not run this helper against Linux/macOS packages: its `APPDATA` isolation does not redirect those platforms' native settings paths.

Regular PR CI checks packages on Windows, Linux, and both macOS architectures; the manually dispatched Windows build checks both onedir and onefile EXEs. Tagged releases build and test all four platform targets. These runs are separate from manual desktop, installer and accessibility walkthroughs. See [build and release](developer/build-and-release.md) and the [acceptance record](acceptance-traceability.md).

## Qt and visual checks

Runtime dependencies pin `PySide6-Essentials==6.8.3` in `pyproject.toml`; this includes the QtCore, QtGui, QtWidgets and QtNetwork modules used by the application. Changing Qt requires rechecking frozen application startup on the target platforms.

Use the [visual QA workflow](ui-visual-qa.md) for screenshots. Rendering images and passing offscreen smoke tests establish that the UI can be built; inspect actual images and native interactions before claiming visual or accessibility acceptance.
