"""The displayed live-log buffer belongs only to the selected FileTail."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QLineEdit, QPlainTextEdit

from mutaui.adapters.log_stream import TrackedLogLines
from mutaui.ui.controllers import pages_controller as pages
from mutaui.ui.preferences import active_language, translate_text


class _Tail:
    def __init__(self, path, **kwargs):
        self.path = Path(path)
        self.last_poll_status = "unchecked"
        self.last_omitted_lines = 0
        self.max_visible_lines = kwargs.get("max_visible_lines")

    def poll(self):
        raise AssertionError("This regression never reads a real log")


class _View(pages.PagesMixin):
    def __init__(self):
        self.tail_file = _Tail("old.log")
        self.tail_lines = TrackedLogLines(maxlen=1200)
        self.tail_lines.extend(["old error", "old info"])
        self.tail_view = QPlainTextEdit()
        self.tail_filter = QLineEdit("error")
        self.follow_tail = QCheckBox()
        self.follow_tail.setChecked(False)
        self.tail_info = QLabel("old.log")
        self.tail_count_label = QLabel()
        self._tail_render_epoch = -1
        self._tail_render_count = 0
        self._tail_render_filter = ""
        self._tail_render_pending = False
        self._tail_poll_pending = False
        self.timer_events = []
        self.pending = []
        self.tail_timer = SimpleNamespace(
            start=lambda duration: self.timer_events.append(("start", duration)),
            stop=lambda: self.timer_events.append(("stop",)),
        )
        self.render_tail()

    def submit(self, work, loaded, *, on_error, on_done):
        self.pending.append((work, loaded, on_error, on_done))

    def schedule_tail_render(self):
        self._tail_render_pending = True

    def complete_poll(self, found):
        _work, loaded, _error, done = self.pending.pop(0)
        loaded(found)
        done()


@pytest.fixture
def view(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(pages, "FileTail", _Tail)
    selected = SimpleNamespace(path="new.log")
    monkeypatch.setattr(
        pages.QFileDialog, "getOpenFileName", lambda *_args: (selected.path, "")
    )
    holder = _View()
    yield holder, selected
    holder.tail_view.close()
    holder.tail_filter.close()
    holder.follow_tail.close()
    holder.tail_info.close()
    holder.tail_count_label.close()
    assert app is not None


def _count(n):
    return translate_text("Log lines: {count}", active_language()).format(count=n)


def test_selecting_quiet_log_immediately_removes_previous_view(view):
    holder, _selected = view
    assert holder.tail_view.toPlainText() == "old error"
    holder.choose_tail_file()
    assert holder.tail_file.path == Path("new.log")
    assert holder.tail_file.max_visible_lines == holder.tail_lines.capacity
    assert holder.tail_view.toPlainText() == ""
    assert holder.tail_count_label.text() == _count(0)
    assert holder.tail_filter.text() == "error"
    assert holder.follow_tail.isChecked() is False
    assert holder.timer_events == [("start", 900)]
    holder.complete_poll([])
    assert holder.tail_view.toPlainText() == ""
    assert holder.tail_count_label.text() == _count(0)


def test_switch_while_old_poll_and_render_pending_never_reopens_old_lines(view):
    holder, _selected = view
    holder.poll_tail()
    holder.schedule_tail_render()
    holder.choose_tail_file()
    assert holder.tail_view.toPlainText() == ""
    assert len(holder.pending) == 1
    holder.complete_poll(["late old error"])
    holder._render_pending_tail()
    assert holder.tail_view.toPlainText() == ""
    holder.poll_tail()
    holder.complete_poll(["new info", "new error"])
    holder._render_pending_tail()
    assert holder.tail_view.toPlainText() == "new error"
    assert holder.tail_count_label.text() == _count(1)


def test_cancel_and_empty_same_owner_poll_preserve_current_view(view):
    holder, selected = view
    old = holder.tail_file
    epoch = holder.tail_lines.epoch
    selected.path = ""
    holder.choose_tail_file()
    assert holder.tail_file is old
    assert holder.tail_lines.epoch == epoch
    assert holder.timer_events == []
    assert holder.pending == []
    holder.poll_tail()
    old.last_poll_status = "unavailable"
    holder.complete_poll([])
    assert holder.tail_view.toPlainText() == "old error"
    assert holder.tail_count_label.text() == _count(1)
    holder.stop_tail_file()
    assert holder.tail_view.toPlainText() == "old error"


def test_filtered_live_log_retires_matching_rows_evicted_by_unmatched_lines(view):
    holder, _selected = view
    holder.tail_lines = TrackedLogLines(maxlen=4)
    holder.tail_view.setMaximumBlockCount(4)
    holder.clear_tail()
    holder.tail_lines.extend(["error old", "info one", "error current", "info two"])
    holder.render_tail()
    assert holder.tail_view.toPlainText() == "error old\nerror current"

    holder.tail_lines.append("info three")
    holder.render_tail()
    assert holder.tail_view.toPlainText() == "error current"
    assert holder.tail_count_label.text() == _count(1)

    holder.tail_lines.append("info four")
    holder.render_tail()
    assert holder.tail_view.toPlainText() == "error current"

    holder.tail_lines.append("info five")
    holder.render_tail()
    assert holder.tail_view.toPlainText() == ""
    assert holder.tail_count_label.text() == _count(0)

    holder.tail_lines.append("error new")
    holder.render_tail()
    assert holder.tail_view.toPlainText() == "error new"
    holder.tail_filter.setText("")
    holder.render_tail()
    assert holder.tail_view.toPlainText() == "\n".join(holder.tail_lines)
    holder.tail_filter.setText("error")
    holder.render_tail()
    assert holder.tail_view.toPlainText() == "error new"
    holder.clear_tail()
    assert holder.tail_view.toPlainText() == ""
    assert holder.tail_count_label.text() == _count(0)
