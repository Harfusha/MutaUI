"""Exercise project-hook consent in the packaged application's self-test."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Sequence
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QWidget

from mutaui.adapters.cli_executor import CommandResult
from mutaui.projects.native_project import load_native_project
from mutaui.services.action_planner import ActionPlanner
from mutaui.ui.project_viewer import NativeProjectActionDialog


def run_project_hook_acceptance() -> None:
    """Verify denial, stale-target rejection, and consent using a non-executing CLI."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication(["mutagen-project-hook-self-test"])

    class FakeExecutor:
        def __init__(self) -> None:
            self.calls: list[tuple[str, ...]] = []

        def run(
            self, argv: Sequence[str], *, timeout_seconds: int, readonly: bool = False
        ) -> CommandResult:
            call = tuple(argv)
            self.calls.append(call)
            if call[:2] != ("project", "start") and call[:2] != ("project", "list"):
                raise AssertionError(f"Unexpected CLI call in self-test: {call!r}")
            return CommandResult(call, 0, "sessions: app", "", 0.0)

    with tempfile.TemporaryDirectory(prefix="mutaui-project-hook-self-test-") as temporary:
        root = Path(temporary)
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
            dialog.action.setCurrentText("start")
            dialog.consent.setChecked(True)
            return dialog

        def typed_confirmation(
            _parent: QWidget | None, _title: str, prompt: str
        ) -> tuple[str, bool]:
            return prompt.removeprefix("Type ").split(" to approve", 1)[0], True

        with (
            patch("mutaui.ui.project_viewer.QInputDialog.getText", typed_confirmation),
            patch("mutaui.ui.project_viewer.QMessageBox.warning") as warning,
            patch("mutaui.ui.project_viewer.QMessageBox.information") as information,
        ):
            denied_executor = FakeExecutor()
            denied = dialog_for(denied_executor)
            denied.execute()
            assert denied_executor.calls == []
            assert "Explicit consent is required for project hooks" in str(warning.call_args)

            stale_executor = FakeExecutor()
            stale = dialog_for(stale_executor)
            stale.shell_consent.setChecked(True)
            project.write_text(original.replace("./destination", "./changed"), encoding="utf-8")
            stale.execute()
            assert stale_executor.calls == []
            assert "changed after preview" in str(warning.call_args)

            project.write_text(original.replace("./destination", "./changed"), encoding="utf-8")
            accepted_executor = FakeExecutor()
            accepted = dialog_for(accepted_executor)
            accepted.shell_consent.setChecked(True)
            accepted.execute()
            assert len(accepted_executor.calls) == 3
            assert accepted_executor.calls[1][0:2] == ("project", "start")
            assert "must-not-run" not in audit.read_text(encoding="utf-8")
            assert information.called
        app.processEvents()
