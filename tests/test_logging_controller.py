from collections import deque
from types import SimpleNamespace

from mutaui.services.monitoring import HistoryStore
from mutaui.ui.controllers.logging_controller import LoggingMixin
from mutaui.ui.preferences import active_language, set_active_language


def test_action_history_localizes_display_but_keeps_stored_and_exported_text(monkeypatch, tmp_path):
    history = HistoryStore(tmp_path / "history.sqlite")
    controller = SimpleNamespace(logs=deque(), recorder=None, history=history)
    export_path = tmp_path / "history.txt"
    monkeypatch.setattr(
        "mutaui.ui.controllers.logging_controller.QFileDialog.getSaveFileName",
        lambda *_args, **_kwargs: (str(export_path), ""),
    )
    old_language = active_language()
    set_active_language("cs")
    try:
        LoggingMixin.add_log(controller, "Application started")
        stored_entry = controller.logs[-1]

        assert [(severity, message) for _, severity, message in history.events()] == [
            ("info", "Application started")
        ]
        assert stored_entry.endswith("Application started")
        assert LoggingMixin._localized_log_entry(stored_entry).endswith("Aplikace spuštěna")

        LoggingMixin.export_logs(controller)

        assert export_path.read_text(encoding="utf-8") == f"{stored_entry}\n"
    finally:
        set_active_language(old_language)
        history.db.close()
