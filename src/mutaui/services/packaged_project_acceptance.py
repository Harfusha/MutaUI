"""Exercise project-hook consent in the packaged application's self-test."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path
from time import monotonic, sleep
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog, QInputDialog

from mutaui.adapters.cli_executor import CommandResult
from mutaui.projects.native_project import load_native_project
from mutaui.services.action_planner import ActionPlanner
from mutaui.ui.preferences import active_language, translate_text
from mutaui.ui.project_viewer import NativeProjectActionDialog


def _dialog_has_workers(dialog: NativeProjectActionDialog) -> bool:
    return bool(
        dialog._running
        or dialog._active_worker is not None
        or dialog._preview_pending
        or dialog._preview_workers
    )


def _wait_for_preview_workers(
    app: QApplication, dialog: NativeProjectActionDialog, *, timeout_seconds: float = 10
) -> None:
    deadline = monotonic() + timeout_seconds
    while dialog._preview_pending or dialog._preview_workers:
        app.processEvents()
        if monotonic() >= deadline:
            raise TimeoutError("Project preview workers did not finish before self-test cleanup.")
        sleep(0.005)
    app.processEvents()


def _cleanup_temp_if_idle(temporary: Path, dialogs: Sequence[NativeProjectActionDialog]) -> bool:
    if any(_dialog_has_workers(dialog) for dialog in dialogs):
        return False
    shutil.rmtree(temporary)
    return True


def run_project_hook_acceptance() -> None:
    """Verify denial, stale-target rejection, and consent using a non-executing CLI."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication(["mutagen-project-hook-self-test"])

    class FakeExecutor:
        def __init__(self) -> None:
            self.calls: list[tuple[str, ...]] = []
            self.sessions: list[dict[str, object]] = []

        def run(
            self, argv: Sequence[str], *, timeout_seconds: int, readonly: bool = False
        ) -> CommandResult:
            call = tuple(argv)
            self.calls.append(call)
            if call[:2] == ("sync", "list"):
                output = json.dumps(self.sessions)
            elif call[:2] == ("forward", "list"):
                output = "[]"
            elif call[:2] == ("project", "start"):
                output = ""
                if "--help" not in call:
                    approved = Path(call[-1])
                    identifier = "proj_" + "a" * 43
                    approved.with_name(approved.name + ".lock").write_text(
                        identifier, encoding="ascii"
                    )
                    snapshot = load_native_project(approved)
                    session = snapshot.sessions[0]
                    self.sessions = [
                        {
                            "identifier": "sync_" + "b" * 43,
                            "name": "app",
                            "paused": False,
                            "labels": {"io.mutagen.project": identifier},
                            "alpha": {
                                "path": str(
                                    (approved.parent / str(session.alpha_or_source)).resolve()
                                ),
                                "protocol": 0,
                            },
                            "beta": {
                                "path": str(
                                    (approved.parent / str(session.beta_or_destination)).resolve()
                                ),
                                "protocol": 0,
                            },
                        }
                    ]
            else:
                raise AssertionError(f"Unexpected CLI call in self-test: {call!r}")
            return CommandResult(call, 0, output, "", 0.0)

    temporary = Path(tempfile.mkdtemp(prefix="mutaui-project-hook-self-test-"))
    dialogs: list[NativeProjectActionDialog] = []

    try:
        root = temporary
        project = root / "mutagen.yml"
        original = (
            "sync:\n  app:\n    alpha: ./source\n    beta: ./destination\n"
            "beforeCreate:\n  - echo must-not-run\n"
        )
        project.write_text(original, encoding="utf-8")
        audit = root / "project-actions.jsonl"

        def dialog_for(executor: FakeExecutor) -> NativeProjectActionDialog:
            dialog = NativeProjectActionDialog(
                load_native_project(project),
                executor,
                audit,
                ActionPlanner(now=monotonic),
            )
            dialogs.append(dialog)
            start_index = dialog.action.findData("start")
            assert start_index >= 0
            dialog.action.setCurrentIndex(start_index)
            return dialog

        language = active_language()
        confirmation_template = translate_text(
            "Type {confirmation} to approve this project action.", language
        )
        prefix, suffix = confirmation_template.split("{confirmation}", 1)

        def typed_confirmation(dialog: QInputDialog) -> int:
            label = dialog.labelText()
            assert label.startswith(prefix) and label.endswith(suffix)
            assert dialog.cancelButtonText() == translate_text("Cancel", language)
            dialog.setTextValue(label.removeprefix(prefix).removesuffix(suffix))
            return QDialog.DialogCode.Accepted

        with (
            patch.object(QInputDialog, "exec", typed_confirmation),
            patch("mutaui.ui.project_viewer.QMessageBox.warning") as warning,
            patch("mutaui.ui.project_viewer.QMessageBox.information") as information,
        ):
            denied_executor = FakeExecutor()
            denied = dialog_for(denied_executor)
            _wait_for_preview_workers(app, denied)
            denied.consent.setChecked(True)
            denied.execute()
            _wait_for_preview_workers(app, denied)
            assert denied_executor.calls == []
            assert warning.call_args.args[2] == translate_text(
                "Explicit consent is required for project hooks or shell commands.", language
            )
            denied.close()

            stale_executor = FakeExecutor()
            stale = dialog_for(stale_executor)
            _wait_for_preview_workers(app, stale)
            stale.consent.setChecked(True)
            stale.shell_consent.setChecked(True)
            project.write_text(original.replace("./destination", "./changed"), encoding="utf-8")
            stale.execute()
            _wait_for_preview_workers(app, stale)
            assert stale_executor.calls == []
            assert warning.call_args.args[2] == translate_text(
                "Native project changed after preview; reload and review it again.", language
            )
            stale.close()

            project.write_text(original.replace("./destination", "./changed"), encoding="utf-8")
            accepted_executor = FakeExecutor()
            accepted = dialog_for(accepted_executor)
            _wait_for_preview_workers(app, accepted)
            accepted.consent.setChecked(True)
            accepted.shell_consent.setChecked(True)
            accepted.execute()
            assert accepted_executor.calls[0] == ("project", "start", "--help")
            mutations = [
                call
                for call in accepted_executor.calls
                if call[:2] == ("project", "start") and "--help" not in call
            ]
            assert len(mutations) == 1
            assert Path(mutations[0][-1]).parent == project.parent
            assert (
                project.with_name(project.name + ".lock").read_text(encoding="ascii")
                == "proj_" + "a" * 43
            )
            assert {call[0] for call in accepted_executor.calls if call[1] == "list"} == {
                "sync",
                "forward",
            }
            assert "must-not-run" not in audit.read_text(encoding="utf-8")
            assert information.called
            accepted.close()
        app.processEvents()
    except BaseException as exc:
        if not _cleanup_temp_if_idle(temporary, dialogs):
            raise RuntimeError(
                f"Project self-test left active workers; temporary project retained at {temporary}"
            ) from exc
        raise
    if not _cleanup_temp_if_idle(temporary, dialogs):
        raise RuntimeError(
            f"Project self-test left active workers; temporary project retained at {temporary}"
        )
