"""Isolated GUI controller branch regressions without native Mutagen side effects.

Exercise skipped/cancelled/invalid states using method unbinding rather than
launching real dialogs, touching the user's default daemon or opening SSH.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer as _app_QTimer
from PySide6.QtWidgets import QFileDialog as _app_QFileDialog
from PySide6.QtWidgets import QInputDialog as _app_QInputDialog
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QMessageBox as _app_QMessageBox

import app as app_module
import mutaui.ui.controllers.onboarding_controller as onboarding_controller_module
import mutaui.ui.controllers.pages_controller as pages_controller_module
from mutaui.services.action_planner import ActionPlanner
from mutaui.ui.portable_import_preview import PortableImportPreviewDialog
from mutaui.ui.session_dialog import SessionDialog
from tests import test_mainwindow_flows as window_fixtures

qapp = window_fixtures.qapp
window = window_fixtures.window


class TextRecorder:
    def __init__(self) -> None:
        self.value = ""
        self.calls: list[str] = []

    def setText(self, text: str) -> None:
        self.value = text
        self.calls.append(text)

    def showMessage(self, text: str, *_args: object) -> None:
        self.setText(text)

    def clear(self) -> None:
        self.calls.clear()


def test_onboarding_cli_picker_cancel_invalid_and_valid(
    monkeypatch: pytest.MonkeyPatch, qapp
) -> None:
    selected = [""]
    status = TextRecorder()
    dialog = SimpleNamespace(
        onboarding_cli_status=status,
        onboarding_test_status=QLabel("Previously run"),
        _onboarding_pending_client=None,
        _onboarding_test_seq=0,
        action_planner=ActionPlanner(now=lambda: 1.0),
    )
    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: (selected[0], ""),
    )
    monkeypatch.setattr(
        onboarding_controller_module,
        "MutagenClient",
        lambda path, *, action_planner: SimpleNamespace(
            binary="" if path == "invalid" else path, action_planner=action_planner
        ),
    )
    monkeypatch.setattr(
        onboarding_controller_module,
        "set_localized_text",
        lambda target, text: target.setText(text),
    )

    app_module.MainWindow.choose_onboarding_cli(dialog)
    assert dialog._onboarding_pending_client is None

    selected[0] = "invalid"
    app_module.MainWindow.choose_onboarding_cli(dialog)
    assert "not an available Mutagen" in status.value
    assert dialog._onboarding_pending_client is None

    selected[0] = "verified-mutagen"
    app_module.MainWindow.choose_onboarding_cli(dialog)
    assert dialog._onboarding_pending_client.binary == "verified-mutagen"
    assert dialog._onboarding_pending_client.action_planner is dialog.action_planner
    assert "Selected CLI:" in status.value


def test_onboarding_cli_and_local_smoke_refuse_missing_binary(
    window,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window.open_onboarding()
    window.client = SimpleNamespace(binary="")
    queued: list[object] = []
    monkeypatch.setattr(
        window,
        "submit",
        lambda func, callback, **kwargs: queued.append((func, callback, kwargs)),
    )

    window.check_onboarding_cli()
    window.run_onboarding_local_test()
    assert not queued
    assert "not found" in window.onboarding_cli_status.text()
    assert "Select or install" in window.onboarding_test_status.text()

    window.client = SimpleNamespace(binary="verified-mutagen")
    window.check_onboarding_cli()
    window.run_onboarding_local_test()
    assert len(queued) == 2
    assert "Checking CLI" in window.onboarding_cli_status.text()
    assert "disposable" in window.onboarding_test_status.text()


def test_onboarding_cli_result_distinguishes_partial_help_failure() -> None:
    status = TextRecorder()
    dialog = SimpleNamespace(onboarding_cli_status=status)
    result = SimpleNamespace(
        capabilities=("sync",),
        architectures=("x86_64",),
        version="Mutagen version 0.18.1",
        error="forward help unavailable",
        binary="selected-mutagen",
    )
    app_module.MainWindow.show_onboarding_cli_result(dialog, result)
    assert "Some help checks failed:" in status.value

    result.error = ""
    app_module.MainWindow.show_onboarding_cli_result(dialog, result)
    assert "Some help checks failed:" not in status.value


@pytest.mark.parametrize(
    ("language", "labels"),
    [
        (
            "en",
            (
                "Selected CLI:",
                "Path:",
                "Not found",
                "Unknown",
                "No session commands confirmed.",
                "Capabilities:",
                "Some help checks failed:",
            ),
        ),
        (
            "cs",
            (
                "Vybrané CLI:",
                "Cesta:",
                "Nenalezeno",
                "Neznámé",
                "Nebyly potvrzeny žádné příkazy relace.",
                "Možnosti:",
                "Některé kontroly nápovědy selhaly:",
            ),
        ),
    ],
)
def test_onboarding_cli_status_labels_follow_language(monkeypatch, language, labels, qapp):
    monkeypatch.setattr(onboarding_controller_module, "active_language", lambda: language)
    monkeypatch.setattr(
        _app_QFileDialog,
        "getOpenFileName",
        lambda *_args: ("selected-mutagen", ""),
    )
    monkeypatch.setattr(
        onboarding_controller_module,
        "MutagenClient",
        lambda path, *, action_planner: SimpleNamespace(binary=path, action_planner=action_planner),
    )
    status = TextRecorder()
    dialog = SimpleNamespace(
        onboarding_cli_status=status,
        onboarding_test_status=QLabel("Previously run"),
        _onboarding_pending_client=None,
        _onboarding_test_seq=0,
        action_planner=ActionPlanner(now=lambda: 1.0),
    )
    app_module.MainWindow.choose_onboarding_cli(dialog)
    assert labels[0] in status.value

    result = SimpleNamespace(
        capabilities=(),
        architectures=(),
        version="Mutagen version 0.18.1",
        error="forward help unavailable",
        binary="",
    )
    app_module.MainWindow.show_onboarding_cli_result(dialog, result)
    assert all(label in status.value for label in labels[1:])


def test_onboarding_completion_updates_and_rolls_back_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    written: list[dict[str, object]] = []
    monkeypatch.setattr(
        onboarding_controller_module, "get_settings_path", lambda: Path("fixture-settings.json")
    )
    monkeypatch.setattr(
        onboarding_controller_module, "_load_reviewed_session_settings",
        lambda _path, conf, *, demo: (dict(conf), "fixture-revision"),
    )
    monkeypatch.setattr(
        onboarding_controller_module,
        "write_settings_if_unchanged",
        lambda _path, conf, *, expected_sha256: written.append(dict(conf)),
    )
    edit = TextRecorder()
    messages = TextRecorder()
    dialog = SimpleNamespace(
        demo=True,
        client=SimpleNamespace(binary=""),
        pending_action=False,
        action_planner=ActionPlanner(now=lambda: 1.0),
        conf={"check_updates_on_startup": False},
        _onboarding_pending_client=SimpleNamespace(binary="selected-mutagen"),
        binary_edit=edit,
        onboarding_update_check=SimpleNamespace(isChecked=lambda: True),
        statusBar=lambda: messages,
    )
    app_module.MainWindow.complete_onboarding(dialog)
    assert dialog.conf["onboarding_completed"] is True
    assert dialog.conf["binary"] == "selected-mutagen"
    assert dialog.conf["check_updates_on_startup"] is True
    assert edit.value == "selected-mutagen"
    assert written[-1]["onboarding_completed"] is True

    # No binary edit widget, no optional update checkbox: both are safe.
    other = SimpleNamespace(
        demo=True,
        client=SimpleNamespace(binary=""),
        pending_action=False,
        action_planner=ActionPlanner(now=lambda: 1.0),
        conf={"check_updates_on_startup": False},
        _onboarding_pending_client=SimpleNamespace(binary="headless-mutagen"),
        statusBar=lambda: messages,
    )
    app_module.MainWindow.complete_onboarding(other)
    assert other.conf["binary"] == "headless-mutagen"
    assert other.conf["onboarding_completed"] is True

    missing = SimpleNamespace(
        demo=True,
        conf={"check_updates_on_startup": False},
        _onboarding_pending_client=None,
        statusBar=lambda: messages,
    )
    app_module.MainWindow.complete_onboarding(missing)
    assert missing.conf["onboarding_completed"] is True
    assert "binary" not in missing.conf

    def fail_save(_path: Path, _conf: object, *, expected_sha256: str | None) -> None:
        raise OSError("read-only profile")

    monkeypatch.setattr(onboarding_controller_module, "write_settings_if_unchanged", fail_save)
    failed_dialog = SimpleNamespace(
        demo=True,
        conf={"onboarding_completed": False, "check_updates_on_startup": False},
        _onboarding_pending_client=None,
        onboarding_update_check=SimpleNamespace(isChecked=lambda: True),
        statusBar=lambda: messages,
    )
    app_module.MainWindow.complete_onboarding(failed_dialog)
    assert failed_dialog.conf["onboarding_completed"] is False
    assert failed_dialog.conf["check_updates_on_startup"] is False
    assert "Could not save onboarding" in messages.value


def test_log_tail_picker_cancel_selection_and_render_coalescing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    selected = [""]
    started: list[int] = []
    requests: list[str] = []
    messages = TextRecorder()
    lines = TextRecorder()
    lines.capacity = 2000
    dialog = SimpleNamespace(
        tail_file=None,
        tail_timer=SimpleNamespace(start=lambda value: started.append(value)),
        tail_lines=lines,
        tail_view=TextRecorder(),
        tail_info=messages,
        clear_tail=lambda: None,
        render_tail=lambda: None,
        poll_tail=lambda: requests.append("poll"),
        _tail_render_pending=False,
        _render_pending_tail=lambda: None,
    )
    monkeypatch.setattr(
        pages_controller_module,
        "set_localized_text",
        lambda target, text, **_kwargs: target.setText(text),
    )
    monkeypatch.setattr(_app_QFileDialog, "getOpenFileName", lambda *_args: (selected[0], ""))
    monkeypatch.setattr(
        pages_controller_module,
        "FileTail",
        lambda path, **kwargs: SimpleNamespace(path=path, **kwargs),
    )
    app_module.MainWindow.choose_tail_file(dialog)
    assert dialog.tail_file is None

    selected[0] = str(tmp_path / "tail.log")
    app_module.MainWindow.choose_tail_file(dialog)
    assert dialog.tail_file.path == selected[0]
    assert started == [900]
    assert requests == ["poll"]

    repaint: list[int] = []
    monkeypatch.setattr(
        _app_QTimer,
        "singleShot",
        lambda delay, callback: repaint.append(delay),
    )
    app_module.MainWindow.schedule_tail_render(dialog)
    app_module.MainWindow.schedule_tail_render(dialog)
    assert repaint == [160]
    assert dialog._tail_render_pending is True


def test_log_tail_export_cancel_success_and_io_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = [""]
    errors: list[str] = []
    dialog = SimpleNamespace(
        tail_view=SimpleNamespace(toPlainText=lambda: "local diagnostic data"),
        history=SimpleNamespace(path=tmp_path / "history.sqlite"),
        report_error=lambda error: errors.append(error),
    )
    monkeypatch.setattr(_app_QFileDialog, "getSaveFileName", lambda *_args: (destination[0], ""))
    app_module.MainWindow.export_tail_file(dialog)
    assert not list(tmp_path.iterdir())

    path = tmp_path / "tail.txt"
    destination[0] = str(path)
    app_module.MainWindow.export_tail_file(dialog)
    assert path.read_text(encoding="utf-8") == "local diagnostic data\n"

    destination[0] = str(tmp_path)
    app_module.MainWindow.export_tail_file(dialog)
    assert errors


def test_portable_import_preview_excludes_missing_controls() -> None:
    profile = SimpleNamespace(profile=SimpleNamespace(id="profile"))
    preset = SimpleNamespace(preset=SimpleNamespace(id="preset"))
    dialog = SimpleNamespace(
        preview=[profile],
        ignore_preview=[preset],
        table=SimpleNamespace(cellWidget=lambda _row, _column: None),
        ignore_table=SimpleNamespace(cellWidget=lambda _row, _column: None),
    )
    assert PortableImportPreviewDialog.profile_choices(dialog) == {}
    assert PortableImportPreviewDialog.ignore_choices(dialog) == {}


def test_session_dialog_directory_picker_preserves_cancel_and_platform_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    selected = [""]
    control = TextRecorder()
    dialog = SimpleNamespace(a=control)
    monkeypatch.setattr(_app_QFileDialog, "getExistingDirectory", lambda *_args: selected[0])
    SessionDialog.browse_alpha(dialog)
    assert control.calls == []

    selected[0] = "/alpha/beta"
    SessionDialog.browse_alpha(dialog)
    expected = os.path.normpath(selected[0]) if os.name == "nt" else selected[0]
    assert control.value == expected


def test_history_clear_respects_optional_recorder(monkeypatch: pytest.MonkeyPatch) -> None:
    history_clears: list[str] = []
    recorder_clears: list[str] = []
    monkeypatch.setattr(
        _app_QMessageBox,
        "question",
        lambda *a, **k: _app_QMessageBox.StandardButton.Yes,
    )
    dialog = SimpleNamespace(
        logs=["old"],
        log_view=TextRecorder(),
        history=SimpleNamespace(clear_events=lambda: history_clears.append("history")),
        recorder=None,
        add_log=lambda message: None,
    )
    app_module.MainWindow.purge_database_history(dialog)
    assert history_clears == ["history"]

    dialog.recorder = SimpleNamespace(
        clear_events=lambda: recorder_clears.append("recorder") is None,
        wait_idle=lambda timeout=4.0: True,
        failed_events=0,
        last_error=None,
    )
    app_module.MainWindow.purge_database_history(dialog)
    assert recorder_clears == ["recorder"]


def test_polling_update_handles_optional_timers() -> None:
    intervals: list[int] = []
    window = SimpleNamespace(
        _tray_idle_mode=False,
        _tray_idle_started_at=None,
        _tray_idle_seconds_pending=0.0,
        isVisible=lambda: True,
        isMinimized=lambda: False,
        metric_period_ms=lambda: 2500,
        poll_period_ms=lambda: 4000,
        metric_timer=SimpleNamespace(setInterval=intervals.append),
        timer=SimpleNamespace(setInterval=intervals.append),
    )

    app_module.MainWindow.update_polling_mode(window)
    assert intervals == [2500, 4000]
    assert window._eco_hidden is False

    del window.metric_timer
    del window.timer
    app_module.MainWindow.update_polling_mode(window)
    assert intervals == [2500, 4000]


def test_tray_notification_empty_and_cancelled_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    shown: list[bool] = []
    requests: list[dict[str, str]] = []
    empty = SimpleNamespace(
        _last_notification_session_keys=(), show_window=lambda: shown.append(True)
    )
    app_module.MainWindow.open_notified_issue(empty)
    assert shown == [True]

    grouped = SimpleNamespace(
        _last_notification_session_keys=(("sync", "sync-id"), ("forward", "forward-id")),
        show_window=lambda: shown.append(True),
        handle_launch_request=requests.append,
    )
    monkeypatch.setattr(_app_QInputDialog, "getItem", lambda *_args, **_kwargs: ("", False))
    monkeypatch.setattr(_app_QMessageBox, "information", lambda *_args, **_kwargs: None)
    app_module.MainWindow.open_notified_issue(grouped)
    assert requests == []


def test_open_onboarding_raises_existing_wizard() -> None:
    calls: list[str] = []
    wizard = SimpleNamespace(
        isVisible=lambda: True,
        raise_=lambda: calls.append("raise"),
        activateWindow=lambda: calls.append("activate"),
    )
    window = SimpleNamespace(onboarding_wizard=wizard)

    app_module.MainWindow.open_onboarding(window)

    assert calls == ["raise", "activate"]
