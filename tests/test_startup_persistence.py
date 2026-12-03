"""Startup preserves original data and isolates demo profiles before IPC/migration."""

import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

import app
from mutaui.adapters.settings import CURRENT_SCHEMA_VERSION, DEFAULT_SETTINGS, write_settings
from mutaui.services.command_line import LaunchCommand
from mutaui.services.portable_import import JOURNAL_NAME, _journal_bytes


def _mock_qapplication(monkeypatch):
    class FakeApplication:
        current = None

        def __init__(self, _arguments):
            type(self).current = self

        @classmethod
        def instance(cls):
            return cls.current

        def setApplicationName(self, _name):
            pass

        def setOrganizationName(self, _name):
            pass

        def setQuitOnLastWindowClosed(self, _enabled):
            pass

    monkeypatch.setattr(app, "_QApplication", FakeApplication)
    return FakeApplication


@pytest.mark.parametrize("configured", [False, True])
def test_demo_profile_scope_never_opens_real_profile_and_restores_environment(
    tmp_path, monkeypatch, configured
):
    real_profile = tmp_path / "real-profile"
    real_profile.mkdir()
    original = b'{"schema_version":0,"theme":"dark"}'
    (real_profile / "settings.json").write_bytes(original)
    if configured:
        monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(real_profile))
    else:
        monkeypatch.delenv("MUTAGEN_CONTROL_CONFIG_DIR", raising=False)
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    previous = os.environ.get("MUTAGEN_CONTROL_CONFIG_DIR")
    with app._isolated_launch_profile(LaunchCommand("focus", demo=True)):
        demo_directory = Path(os.environ["MUTAGEN_CONTROL_CONFIG_DIR"])
        assert demo_directory != real_profile
        assert demo_directory.is_dir()
        assert app._settings_path().parent == demo_directory
        app._prepare_profile_data()
        write_settings(app._settings_path(), {"theme": "light"})
        assert (real_profile / "settings.json").read_bytes() == original
        assert list(real_profile.iterdir()) == [real_profile / "settings.json"]
    assert os.environ.get("MUTAGEN_CONTROL_CONFIG_DIR") == previous
    assert not demo_directory.exists()
    assert (real_profile / "settings.json").read_bytes() == original


def test_demo_scope_restores_environment_on_failed_startup(tmp_path, monkeypatch):
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "custom")
    with (
        pytest.raises(RuntimeError),
        app._isolated_launch_profile(LaunchCommand("focus", demo=True)),
    ):
        temporary = Path(os.environ["MUTAGEN_CONTROL_CONFIG_DIR"])
        raise RuntimeError("initialization failed")
    assert os.environ["MUTAGEN_CONTROL_CONFIG_DIR"] == str(tmp_path)
    assert os.environ["QT_QPA_PLATFORM"] == "custom"
    assert not temporary.exists()


def test_corrupt_settings_without_backup_start_with_warning_and_preserve_original(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "settings.json"
    original = b'{"theme":'
    path.write_bytes(original)
    loaded = app._prepare_profile_data()
    assert loaded is not None
    assert loaded.values == DEFAULT_SETTINGS
    assert loaded.warnings
    assert any("preserved without migration" in warning for warning in loaded.warnings)
    assert path.read_bytes() == original
    assert not (tmp_path / "settings.json.last-valid.bak").exists()


def test_future_settings_remain_exact_and_saving_current_defaults_is_blocked(tmp_path, monkeypatch):
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "settings.json"
    original = json.dumps(
        {"schema_version": CURRENT_SCHEMA_VERSION + 1, "future": {"retain": 1}}
    ).encode()
    path.write_bytes(original)
    loaded = app._prepare_profile_data()
    assert loaded is not None
    assert loaded.values["schema_version"] == CURRENT_SCHEMA_VERSION + 1
    assert loaded.warnings
    assert path.read_bytes() == original
    with pytest.raises(OSError, match="newer application"):
        write_settings(path, dict(DEFAULT_SETTINGS))
    assert path.read_bytes() == original


def test_corrupt_history_reaches_window_fallback_with_visible_warning(tmp_path, monkeypatch):
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "metrics.sqlite3"
    original = b"not a SQLite database"
    path.write_bytes(original)
    loaded = app._prepare_profile_data()
    assert loaded is not None
    assert any("in-memory history" in warning for warning in loaded.warnings)
    assert path.read_bytes() == original


def test_explicit_self_test_history_failure_is_not_reported_as_acceptance_success(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    path = tmp_path / "required.sqlite3"
    path.write_bytes(b"corrupt")
    monkeypatch.setenv("MUTAUI_SELF_TEST_HISTORY_PATH", str(path))
    with pytest.raises(sqlite3.DatabaseError):
        app._prepare_profile_data()


def test_startup_recovers_import_before_settings_migration(tmp_path, monkeypatch):
    import base64

    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    settings = tmp_path / "settings.json"
    write_settings(settings, {"theme": "dark"})
    original = settings.read_bytes()
    replacement = b"interrupted new settings"
    settings.write_bytes(replacement)
    (tmp_path / JOURNAL_NAME).write_bytes(
        _journal_bytes(
            {
                "schema_version": 1,
                "state": "prepared",
                "files": {
                    settings.name: {
                        "before": base64.b64encode(original).decode(),
                        "after": base64.b64encode(replacement).decode(),
                    }
                },
            }
        )
    )
    loaded = app._prepare_profile_data()
    assert loaded is not None
    assert loaded.values["theme"] == "dark"
    assert settings.read_bytes() == original
    assert not (tmp_path / JOURNAL_NAME).exists()


def test_primary_gui_shows_localized_broker_error_and_keeps_stderr_and_exit_code(
    tmp_path, monkeypatch, capsys
):
    from mutaui.services import instance_lifecycle

    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    settings = tmp_path / "settings.json"
    settings.write_text('{"language":"cs"}', encoding="utf-8")
    before = settings.read_bytes()
    dialogs = []
    _mock_qapplication(monkeypatch)
    monkeypatch.setattr(app._QMessageBox, "critical", lambda *args: dialogs.append(args))

    class FailedBroker:
        def __init__(self):
            self.closed = False

        def start_or_forward(self, _message):
            raise instance_lifecycle.InstanceLifecycleError("socket unavailable")

        def close(self):
            self.closed = True

    broker = FailedBroker()
    monkeypatch.setattr(instance_lifecycle, "SingleInstanceBroker", lambda: broker)

    assert app._run_gui(LaunchCommand("focus")) == 2
    assert "Mutagen Control: socket unavailable" in capsys.readouterr().err
    assert broker.closed
    assert len(dialogs) == 1
    assert dialogs[0][0] is None
    assert dialogs[0][1] == "Mutagen Control se nepodařilo spustit"
    assert (
        "Nepodařilo se bezpečně zajistit koordinaci jediné instance Mutagen Control."
        in dialogs[0][2]
    )
    assert settings.read_bytes() == before


@pytest.mark.parametrize("command", ["focus", "open_folder"])
def test_primary_gui_shows_data_error_even_when_stderr_write_fails(tmp_path, monkeypatch, command):
    from mutaui.services import instance_lifecycle

    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    settings = tmp_path / "settings.json"
    settings.write_text('{"language":"en"}', encoding="utf-8")
    before = settings.read_bytes()
    dialogs = []
    writes = []
    _mock_qapplication(monkeypatch)
    monkeypatch.setattr(app._QMessageBox, "critical", lambda *args: dialogs.append(args))
    monkeypatch.setattr(
        app,
        "_write_launch_output",
        lambda message, *, error: writes.append((message, error)) and False,
    )

    class PrimaryBroker:
        def start_or_forward(self, _message):
            return True

        def close(self):
            writes.append(("broker closed", False))

    monkeypatch.setattr(instance_lifecycle, "SingleInstanceBroker", PrimaryBroker)

    def fail_prepare():
        raise OSError("denied")

    monkeypatch.setattr(app, "_prepare_profile_data", fail_prepare)

    launch = LaunchCommand(command, str(tmp_path) if command == "open_folder" else None)
    assert app._run_gui(launch) == 2
    assert writes[0] == ("Mutagen Control: data migration failed: denied\n", True)
    assert writes[-1] == ("broker closed", False)
    assert len(dialogs) == 1
    assert dialogs[0][1] == "Mutagen Control could not start"
    assert "Mutagen Control could not safely prepare its profile." in dialogs[0][2]
    assert settings.read_bytes() == before


def test_startup_error_dialog_is_suppressed_for_self_test_and_cli_route(monkeypatch):
    from mutaui.services import instance_lifecycle

    dialogs = []
    qapp_type = _mock_qapplication(monkeypatch)
    qapp = qapp_type([])
    monkeypatch.setattr(app._QMessageBox, "critical", lambda *args: dialogs.append(args))
    app._show_startup_error(
        qapp, LaunchCommand("focus", self_test=True), "failed", "chyba", "details"
    )

    class FailedBroker:
        def start_or_forward(self, _message):
            raise instance_lifecycle.InstanceLifecycleError("unavailable")

        def close(self):
            pass

    monkeypatch.setattr(instance_lifecycle, "SingleInstanceBroker", FailedBroker)
    assert app._run_gui(LaunchCommand("doctor")) == 2
    assert not dialogs


def test_explicit_recovery_self_test_selects_fixture_profile_not_normal_profile(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("MUTAGEN_CONTROL_CONFIG_DIR", raising=False)
    history = tmp_path / "fixture" / "metrics.sqlite3"
    monkeypatch.setenv("MUTAUI_SELF_TEST_HISTORY_PATH", str(history))
    with app._isolated_launch_profile(LaunchCommand("focus", self_test=True)):
        assert app._settings_path().parent == history.parent
    assert "MUTAGEN_CONTROL_CONFIG_DIR" not in os.environ


def test_self_test_worker_deadline_cannot_report_success(tmp_path, monkeypatch):
    import sys

    log = tmp_path / "self-test.log"
    monkeypatch.setenv("MUTAUI_SELF_TEST_LOG", str(log))
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(app, "_prepare_profile_data", lambda: None)
    monkeypatch.setattr(
        app,
        "_QApplication",
        lambda *_: SimpleNamespace(
            setApplicationName=lambda *_: None,
            setOrganizationName=lambda *_: None,
            setQuitOnLastWindowClosed=lambda *_: None,
            processEvents=lambda: None,
        ),
    )
    fake_window = SimpleNamespace(
        snapshot=object(),
        pages=SimpleNamespace(count=lambda: 0),
        show=lambda: None,
        apply_snapshot=lambda *_: None,
        cpu_chart=object(),
        mem_chart=object(),
        register_message=object(),
        set_page=lambda *_: None,
        server_selector=SimpleNamespace(count=lambda: 0),
        pool=SimpleNamespace(waitForDone=lambda ms: False),
        close=lambda: pytest.fail("must not destroy a window while its workers are active"),
    )
    monkeypatch.setattr(app, "MainWindow", lambda **_: fake_window)
    monkeypatch.setitem(sys.modules, "shiboken6", SimpleNamespace(isValid=lambda *_: True))
    monkeypatch.setattr(
        "mutaui.services.packaged_project_acceptance.run_project_hook_acceptance", lambda: None
    )

    def failure_exit(code):
        raise SystemExit(code)

    monkeypatch.setattr(app._os, "_exit", failure_exit)
    with pytest.raises(SystemExit) as result:
        app._run_gui(LaunchCommand("focus", self_test=True))
    assert result.value.code == 1
    assert "shutdown deadline" in log.read_text()
    assert "OK:" not in log.read_text()
