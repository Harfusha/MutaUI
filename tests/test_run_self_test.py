import ast
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Iterator
from unittest.mock import patch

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



def test_isolated_build_runner_never_uses_inherited_profile_history_or_log(monkeypatch, tmp_path):
    profile = tmp_path / "existing-profile"
    profile.mkdir()
    settings = profile / "settings.json"
    settings.write_bytes(b"synthetic settings")
    history = profile / "history.sqlite3"
    history.write_bytes(b"synthetic history")
    log = tmp_path / "existing.log"
    log.write_bytes(b"synthetic existing log")
    previous = {
        "MUTAGEN_CONTROL_CONFIG_DIR": str(profile),
        "MUTAUI_SELF_TEST_HISTORY_PATH": str(history),
        "MUTAUI_SELF_TEST_EXPECT_RECOVERED_THEME": "dark",
        "MUTAUI_SELF_TEST_LOG": str(log),
        "RUNNER_TEMP": str(tmp_path),
        "QT_QPA_PLATFORM": "xcb",
    }
    for key, value in previous.items():
        monkeypatch.setenv(key, value)
    observed = []

    # Confirm the actual app enters its normal temporary self-test profile
    # when the packaged child receives the isolated environment.
    source = Path(__file__).parents[1] / "app.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                    and node.name == "_isolated_launch_profile")
    scope = {
        "_contextmanager": contextmanager, "_os": os, "_tempfile": tempfile,
        "_Path": Path, "_LaunchCommand": object, "_Iterator": Iterator,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), "exec"), scope)

    # Reproduce the old builder's direct child launch (with its offscreen
    # switch but no isolation), using only the actual app context manager.
    builder = (source.parent / "build_fast.cmd").read_text(encoding="utf-8")
    if "--isolated-profile" not in builder:
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            with scope["_isolated_launch_profile"](SimpleNamespace(demo=False, self_test=True)):
                assert Path(os.environ["MUTAGEN_CONTROL_CONFIG_DIR"]) != profile

    class FakeProcess:
        def __init__(self, argv, *, env, **_kwargs):
            assert argv[-1] == "--self-test"
            assert env["QT_QPA_PLATFORM"] == "offscreen"
            assert env["RUNNER_TEMP"] == str(tmp_path)
            assert all(key not in env for key in (
                "MUTAGEN_CONTROL_CONFIG_DIR", "MUTAUI_SELF_TEST_HISTORY_PATH",
                "MUTAUI_SELF_TEST_EXPECT_RECOVERED_THEME",
            ))
            fresh_log = Path(env["MUTAUI_SELF_TEST_LOG"])
            assert fresh_log != log and fresh_log.parent != tmp_path
            observed.append(fresh_log)
            # Fake the child process boundary; the original process env is restored.
            with patch.dict(os.environ, env, clear=True):
                launch = SimpleNamespace(demo=False, self_test=True)
                with scope["_isolated_launch_profile"](launch):
                    candidate_profile = Path(os.environ["MUTAGEN_CONTROL_CONFIG_DIR"])
                    assert candidate_profile != profile and candidate_profile.is_dir()
                assert not candidate_profile.exists()
                assert "MUTAGEN_CONTROL_CONFIG_DIR" not in os.environ
            fresh_log.write_text(
                run_self_test.SUCCESS_MARKER + " " + run_self_test.PROJECT_HOOKS_MARKER,
                encoding="utf-8",
            )

        def poll(self):
            return 0

    monkeypatch.setattr(run_self_test.subprocess, "Popen", FakeProcess)
    assert run_self_test.run_self_test(
        tmp_path / "MutagenControl", isolated_profile=True, require_project_hooks=True
    ) == 0
    assert len(observed) == 1 and not observed[0].parent.exists()
    assert settings.read_bytes() == b"synthetic settings"
    assert history.read_bytes() == b"synthetic history"
    assert log.read_bytes() == b"synthetic existing log"
    assert all(os.environ[key] == value for key, value in previous.items())


def test_explicit_self_test_fixture_retains_its_operator_selected_profile(monkeypatch, tmp_path):
    profile = tmp_path / "synthetic-fixture"
    log = tmp_path / "fixture.log"
    explicit = {
        "MUTAGEN_CONTROL_CONFIG_DIR": str(profile),
        "MUTAUI_SELF_TEST_HISTORY_PATH": str(profile / "history.sqlite3"),
        "MUTAUI_SELF_TEST_EXPECT_RECOVERED_THEME": "dark",
        "MUTAUI_SELF_TEST_LOG": str(log),
    }
    for key, value in explicit.items():
        monkeypatch.setenv(key, value)

    class FakeProcess:
        def __init__(self, _argv, *, env, **_kwargs):
            assert all(env[key] == value for key, value in explicit.items())
            Path(env["MUTAUI_SELF_TEST_LOG"]).write_text(run_self_test.SUCCESS_MARKER, "utf-8")

        def poll(self):
            return 0

    monkeypatch.setattr(run_self_test.subprocess, "Popen", FakeProcess)
    assert run_self_test.run_self_test(tmp_path / "MutagenControl") == 0
    assert log.read_text(encoding="utf-8") == run_self_test.SUCCESS_MARKER


def test_isolated_profile_cli_flag_reaches_existing_runner(monkeypatch, tmp_path):
    executable = tmp_path / "MutagenControl"
    observed = []
    monkeypatch.setattr(
        run_self_test.sys, "argv",
        ["run_self_test.py", str(executable), "--isolated-profile", "--require-project-hooks"],
    )
    monkeypatch.setattr(
        run_self_test, "run_self_test", lambda *args, **kwargs: observed.append((args, kwargs)) or 0
    )
    assert run_self_test.main() == 0
    assert observed == [((executable,), {
        "timeout_seconds": 120.0, "require_project_hooks": True, "isolated_profile": True,
    })]


def test_all_ordinary_windows_gui_builders_use_isolated_marker_checked_smoke():
    root = Path(__file__).parents[1]
    executables = {
        "build_fast.cmd": r"dist-fast\MutagenControl\MutagenControl.exe",
        "build_exe.cmd": r"dist\MutagenControl.exe",
        "build_debug.cmd": r"dist-debug\MutagenControl-Debug\MutagenControl-Debug.exe",
    }
    for filename, executable in executables.items():
        script = (root / filename).read_text(encoding="utf-8")
        assert (
            r'".venv\Scripts\python.exe" scripts\run_self_test.py '
            f'"{executable}" --isolated-profile --require-project-hooks'
        ) in script
        assert f'"{executable}" --self-test' not in script
    assert 'call "%~dp0build_fast.cmd"' in (root / "build_portable_folder.cmd").read_text(
        encoding="utf-8"
    )
