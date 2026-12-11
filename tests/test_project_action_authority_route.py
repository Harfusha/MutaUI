from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from mutaui.projects.native_project import load_native_project
from mutaui.ui.controllers.session_table_controller import SessionTableMixin
from mutaui.ui.project_viewer import NativeProjectActionDialog


def _app():
    return QApplication.instance() or QApplication([])


def _wait_for_preview_workers(dialog):
    loop = QEventLoop()
    poll = QTimer()
    poll.setInterval(5)
    poll.timeout.connect(
        lambda: loop.quit() if not dialog._preview_pending and not dialog._preview_workers else None
    )
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    poll.start()
    timeout.start(10000)
    loop.exec()
    poll.stop()
    timeout.stop()
    assert not dialog._preview_pending
    assert not dialog._preview_workers
    QApplication.processEvents()


def test_session_table_project_route_passes_action_planner(monkeypatch, tmp_path):
    _app()
    from mutaui.ui import project_viewer

    planner = object()
    opened = []

    class Dialog:
        def __init__(self, path, **kwargs):
            opened.append((path, kwargs))

        def exec(self):
            pass

    monkeypatch.setattr(project_viewer, "NativeProjectViewerDialog", Dialog)
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path))
    window = SimpleNamespace(
        showNormal=lambda: None,
        raise_=lambda: None,
        activateWindow=lambda: None,
        client=SimpleNamespace(binary=None),
        action_planner=planner,
    )

    SessionTableMixin.handle_launch_request(
        window, {"command": "open_project", "path": str(tmp_path / "mutagen.yml")}
    )

    assert opened[0][1]["action_planner"] is planner


@pytest.mark.parametrize(
    ("language", "expected_warning"),
    [
        ("en", "Action planning is unavailable; no project action was run."),
        ("cs", "Plánování akce není dostupné; akce projektu nebyla spuštěna."),
    ],
)
def test_project_mutation_without_action_planner_does_not_dispatch(
    monkeypatch, tmp_path, language, expected_warning
):
    _app()
    from mutaui.ui import preferences

    monkeypatch.setattr(preferences, "_ACTIVE_LANGUAGE", language)
    project = tmp_path / "mutagen.yml"
    project.write_text("sync: {}\n", encoding="utf-8")
    executor = SimpleNamespace(calls=[])
    warnings = []
    submitted = []

    def run(*args, **kwargs):
        executor.calls.append((args, kwargs))

    executor.run = run
    dialog = NativeProjectActionDialog(
        load_native_project(project), executor, tmp_path / "audit.jsonl"
    )
    dialog.action.setCurrentIndex(dialog.action.findData("start"))
    _wait_for_preview_workers(dialog)
    assert dialog._preview_plan is not None and dialog._preview_plan.action == "start", (
        dialog.preview.toPlainText(),
        dialog._preview_key,
        dialog._preview_generation,
        dialog._preview_workers,
    )
    assert dialog._preview_key == (str(project), "start", "")
    dialog.consent.setChecked(True)
    dialog.shell_consent.setChecked(True)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[2]))
    monkeypatch.setattr(dialog, "_start_worker", lambda *args: submitted.append(args))

    dialog.execute(async_execution=True)

    assert submitted == []
    assert executor.calls == []
    assert warnings == [expected_warning]
    dialog.close()
