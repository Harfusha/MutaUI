import os
import shutil
import subprocess
from pathlib import Path

from scripts import run_self_test


def test_packaged_runner_requires_success_marker_and_clean_shutdown(monkeypatch, tmp_path: Path):
    log_path = tmp_path / "self-test.log"

    class FakeProcess:
        def __init__(self, argv, *, env, **_kwargs):
            assert argv[-1] == "--self-test"
            assert env["QT_QPA_PLATFORM"] == "offscreen"
            Path(env["MUTAUI_SELF_TEST_LOG"]).write_text(
                run_self_test.SUCCESS_MARKER, encoding="utf-8"
            )
            self.exit_code = 0
            self.terminated = False

        def poll(self):
            return self.exit_code

        def terminate(self):
            self.terminated = True
            self.exit_code = 0

        def wait(self, timeout=None):
            return self.exit_code

    monkeypatch.setattr(run_self_test, "_log_path", lambda: log_path)
    monkeypatch.setattr(run_self_test.subprocess, "Popen", FakeProcess)

    assert run_self_test.run_self_test(tmp_path / "MutagenControl") == 0


def test_candidate_runner_requires_project_hook_marker(monkeypatch, tmp_path: Path, capsys):
    log_path = tmp_path / "self-test.log"

    class FakeProcess:
        def __init__(self, _argv, *, env, **_kwargs):
            Path(env["MUTAUI_SELF_TEST_LOG"]).write_text(
                run_self_test.SUCCESS_MARKER, encoding="utf-8"
            )

        def poll(self):
            return 0

    monkeypatch.setattr(run_self_test, "_log_path", lambda: log_path)
    monkeypatch.setattr(run_self_test.subprocess, "Popen", FakeProcess)

    assert run_self_test.run_self_test(tmp_path / "MutagenControl", require_project_hooks=True) == 1
    assert "project hook consent" in capsys.readouterr().err.lower()


def test_candidate_runner_accepts_project_hook_marker(monkeypatch, tmp_path: Path):
    log_path = tmp_path / "self-test.log"

    class FakeProcess:
        def __init__(self, _argv, *, env, **_kwargs):
            Path(env["MUTAUI_SELF_TEST_LOG"]).write_text(
                run_self_test.SUCCESS_MARKER + " " + run_self_test.PROJECT_HOOKS_MARKER,
                encoding="utf-8",
            )
            self.exit_code = 0

        def poll(self):
            return self.exit_code

        def terminate(self):
            self.exit_code = 0

        def wait(self, timeout=None):
            return self.exit_code

    monkeypatch.setattr(run_self_test, "_log_path", lambda: log_path)
    monkeypatch.setattr(run_self_test.subprocess, "Popen", FakeProcess)

    assert run_self_test.run_self_test(tmp_path / "MutagenControl", require_project_hooks=True) == 0


def test_packaged_runner_reports_early_exit(monkeypatch, tmp_path: Path, capsys):
    log_path = tmp_path / "self-test.log"

    class FakeProcess:
        def __init__(self, *_args, **_kwargs):
            self.exit_code = 7

        def poll(self):
            return self.exit_code

    monkeypatch.setattr(run_self_test, "_log_path", lambda: log_path)
    monkeypatch.setattr(run_self_test.subprocess, "Popen", FakeProcess)

    assert run_self_test.run_self_test(tmp_path / "MutagenControl") == 7
    assert "exit code 7" in capsys.readouterr().err


def test_success_marker_does_not_hide_native_shutdown_crash(monkeypatch, tmp_path, capsys):
    log_path = tmp_path / "self-test.log"

    class CrashedProcess:
        def __init__(self, _argv, *, env, **_kwargs):
            Path(env["MUTAUI_SELF_TEST_LOG"]).write_text(run_self_test.SUCCESS_MARKER)

        def poll(self):
            return 139

    monkeypatch.setattr(run_self_test, "_log_path", lambda: log_path)
    monkeypatch.setattr(run_self_test.subprocess, "Popen", CrashedProcess)
    assert run_self_test.run_self_test(tmp_path / "MutagenControl") == 139
    assert "exit code 139" in capsys.readouterr().err


if os.name == "nt" and shutil.which("pwsh") is not None:

    def test_powershell_wrapper_preserves_exit_code_when_crash_diagnostic_fails():
        wrapper = Path(__file__).parents[1] / "scripts" / "run-self-test.ps1"
        command = """
function python { $global:LASTEXITCODE = 3221225477 }
function Get-WinEvent { $global:LASTEXITCODE = -1; throw 'synthetic event log unavailable' }
try {
    . $env:MUTAUI_TEST_WRAPPER -Executable 'MutagenControl.exe' -Label 'Rollback'
    exit 4
} catch {
    [Console]::WriteLine($_.Exception.Message)
    exit 0
}
"""
        environment = os.environ.copy()
        environment.update(
            {
                "GITHUB_ACTIONS": "true",
                "RUNNER_ENVIRONMENT": "github-hosted",
                "RUNNER_OS": "Windows",
                "MUTAUI_TEST_WRAPPER": str(wrapper),
            }
        )
        result = subprocess.run(
            [shutil.which("pwsh"), "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            env=environment,
            check=False,
        )

        assert result.returncode == 0, result.stderr
        assert "Rollback EXE self-test failed (exit code 3221225477)" in result.stdout


def test_success_marker_does_not_hide_stuck_process(monkeypatch, tmp_path):
    log_path = tmp_path / "self-test.log"
    events = []

    class StuckProcess:
        def __init__(self, _argv, *, env, **_kwargs):
            Path(env["MUTAUI_SELF_TEST_LOG"]).write_text(run_self_test.SUCCESS_MARKER)

        def poll(self):
            return None

        def kill(self):
            events.append("kill")

        def wait(self):
            events.append("wait")

    clock = iter((0.0, 0.1, 2.0))
    monkeypatch.setattr(run_self_test, "_log_path", lambda: log_path)
    monkeypatch.setattr(run_self_test.subprocess, "Popen", StuckProcess)
    monkeypatch.setattr(run_self_test.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(run_self_test.time, "sleep", lambda _: None)
    assert run_self_test.run_self_test(tmp_path / "MutagenControl", timeout_seconds=1) == 124
    assert events == ["kill", "wait"]
