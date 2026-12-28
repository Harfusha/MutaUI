"""History count follows the actual visible entries after confirmed cleanup."""

import os
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch

import pytest


class FakeView:
    def __init__(self):
        self.text = ""
        self.position = 0

    def isVisible(self):
        return True

    def document(self):
        return self

    def blockCount(self):
        return self.text.count("\n") + 1

    def verticalScrollBar(self):
        return self

    def value(self):
        return self.position

    def maximum(self):
        return len(self.text)

    def setValue(self, value):
        self.position = value

    def setPlainText(self, text):
        self.text = text

    def clear(self):
        self.text = ""


def exercise_history_count(controller, case):
    old = "".join(["synthetic ", "same entry"])
    window = SimpleNamespace(
        logs=deque([old, "synthetic second"], maxlen=800), log_view=FakeView(), log_count_label=SimpleNamespace(),
        demo=False, _history_purge_pending=False, isMinimized=lambda: False,
    )
    window.log_count_label.text = "2 entries"
    window.log_count_label.czech = "2 položky"
    pending, info, errors, database_calls = [], [], [], []
    results = [False] if case == "delayed_failure" else (
        [None, True] if case == "delayed_retry" else [True]
    )
    initial_result = (
        True if case == "immediate_success" else False if case == "immediate_failure" else None
    )

    class Recorder:
        last_error = "synthetic database failure"

        def clear_events(self):
            database_calls.append("clear")
            return initial_result

        def take_completed_clear_result(self):
            return results.pop(0)

        def add_event(self, message, severity):
            pass

    window.recorder = None if case == "fallback_success" else Recorder()
    window.history = SimpleNamespace(
        clear_events=lambda: database_calls.append("fallback"),
        add_event=lambda *args: None,
    )
    window.render_log_view = lambda: controller.LoggingMixin.render_log_view(window)
    window._localized_log_entry = controller.LoggingMixin._localized_log_entry
    window._finish_pending_history_purge = lambda: controller.LoggingMixin._finish_pending_history_purge(window)

    def set_text(widget, text, *, czech=None):
        widget.text = text
        # The current localization catalog already translates the old zero label.
        widget.czech = czech or {"0 entries": "0 položek"}.get(text, text)

    def append_text(view, text, **kwargs):
        view.text = f"{view.text}\n{text}" if view.text else text

    with patch.object(controller, "active_language", lambda: "en"), \
         patch.object(controller, "translate_text", lambda text, language: text), \
         patch.object(controller, "set_localized_text", set_text), \
         patch.object(controller, "append_plain_text_preserving_view", append_text), \
         patch.object(controller.QTimer, "singleShot", lambda delay, callback: pending.append(callback)), \
         patch.object(controller.QMessageBox, "information", lambda *args: info.append(args[2])), \
         patch.object(controller.QMessageBox, "critical", lambda *args: errors.append(args[2])):
        if case == "clear_view":
            controller.LoggingMixin.clear_logs(window)
            assert database_calls == []
        elif case == "append":
            window.logs.clear()
            controller.LoggingMixin.add_log(window, "synthetic new event")
        else:
            controller.LoggingMixin.purge_database_history(window)
            if case.startswith("delayed"):
                assert window._history_purge_pending
                assert len(pending) == 1
                if case in {"delayed_new", "delayed_failure", "delayed_no_view"}:
                    controller.LoggingMixin.add_log(window, "synthetic post-review event")
                elif case == "delayed_same_text":
                    new = "".join(["synthetic ", "same entry"])
                    assert new == old and new is not old
                    window.logs.append(new)
                    set_text(window.log_count_label, "3 entries", czech="3 položky")
                if case == "delayed_no_view":
                    window.log_view = None
                pending.pop(0)()
                if case == "delayed_retry":
                    assert window._history_purge_pending
                    assert len(window.logs) == 2
                    assert window.log_count_label.text == "2 entries"
                    pending.pop(0)()
                assert not window._history_purge_pending

    if case in {"delayed_failure", "immediate_failure"}:
        expected = 3 if case == "delayed_failure" else 2
        assert len(window.logs) == expected
        assert len(errors) == 1
    elif case in {"delayed_new", "delayed_same_text", "delayed_no_view", "append"}:
        expected = 1
        assert len(window.logs) == 1
        assert not errors
        if case == "delayed_same_text":
            assert window.logs[0] == old and window.logs[0] is not old
    else:
        expected = 0
        assert not window.logs
        assert not errors
    assert window.log_count_label.text == f"{expected} {'entry' if expected == 1 else 'entries'}"
    assert window.log_count_label.czech == {
        0: "0 položek", 1: "1 položka", 2: "2 položky", 3: "3 položky"
    }[expected]


@pytest.mark.parametrize("case", [
    "delayed_new", "delayed_same_text", "delayed_no_view", "delayed_empty",
    "delayed_retry", "delayed_failure", "immediate_success", "immediate_failure",
    "fallback_success", "clear_view", "append",
])
def test_log_count_tracks_confirmed_visible_entries(case):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from mutaui.ui.controllers import logging_controller

    exercise_history_count(logging_controller, case)
