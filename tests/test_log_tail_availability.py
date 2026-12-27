"""Live log status belongs to the current source, not a stale callback."""

from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from mutaui.adapters.log_stream import TrackedLogLines
from mutaui.ui.controllers import pages_controller as pages


class _Tail:
    def __init__(self, path, **_kwargs):
        self.path = Path(path)
        self.last_poll_status = "unchecked"

    def poll(self):
        raise AssertionError("Synthetic UI fixture never reads a real log.")


class _Label:
    def __init__(self):
        self.value = ""
        self.english = ""
        self.czech = ""

    def setText(self, value):
        self.value = value


class _Harness(pages.PagesMixin):
    def __init__(self):
        self.tail_file = _Tail("old.log")
        self.tail_lines = TrackedLogLines()
        self.tail_lines.extend(["old line"])
        self.tail_info = _Label()
        self._tail_poll_pending = False
        self.pending = []
        self.timer_events = []
        self.renders = 0
        self.tail_timer = SimpleNamespace(
            start=lambda duration: self.timer_events.append(("start", duration)),
            stop=lambda: self.timer_events.append(("stop",)),
        )

    def submit(self, work, loaded, *, on_error, on_done):
        self.pending.append((work, loaded, on_error, on_done))

    def clear_tail(self):
        self.tail_lines.clear()
        self.renders += 1

    def schedule_tail_render(self):
        self.renders += 1

    def complete(self, tail, status, found):
        tail.last_poll_status = status
        _, loaded, _, done = self.pending.pop(0)
        loaded(found)
        done()


class LiveLogAvailabilityTests(TestCase):
    def setUp(self):
        self.language = "en"
        self.selected = "new.log"

        def localized(label, text, *, czech=None):
            label.english = text
            label.czech = czech or text
            label.setText(label.czech if self.language == "cs" else text)

        self.patch = patch.multiple(
            pages, FileTail=_Tail,
            QFileDialog=SimpleNamespace(getOpenFileName=lambda *_args: (self.selected, "")),
            active_language=lambda: self.language,
            translate_text=lambda text, _language: text,
            set_localized_text=localized,
        )
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_checking_then_readable_idle_has_current_status(self):
        holder = _Harness()
        holder.choose_tail_file()
        self.assertIn("Checking log read-only", holder.tail_info.value)
        self.assertEqual(list(holder.tail_lines), [])
        holder.complete(holder.tail_file, "readable", [])
        self.assertIn("Monitoring read-only: new.log", holder.tail_info.value)
        self.assertEqual(holder.timer_events, [("start", 900)])

    def test_unavailable_keeps_last_lines_and_recovers_without_stop(self):
        holder = _Harness()
        tail = holder.tail_file
        holder.poll_tail()
        holder.complete(tail, "unavailable", [])
        self.assertIn("temporarily unavailable", holder.tail_info.value)
        self.assertEqual(list(holder.tail_lines), ["old line"])
        self.assertIs(holder.tail_file, tail)
        self.assertEqual(holder.timer_events, [])
        holder.poll_tail()
        holder.complete(tail, "readable", ["new line"])
        self.assertIn("Monitoring read-only", holder.tail_info.value)
        self.assertEqual(list(holder.tail_lines), ["old line", "new line"])

    def test_old_source_cannot_change_new_checking_label_or_lines(self):
        holder = _Harness()
        old = holder.tail_file
        holder.poll_tail()
        holder.choose_tail_file()
        holder.complete(old, "unavailable", ["late old line"])
        self.assertIn("Checking log read-only: new.log", holder.tail_info.value)
        self.assertEqual(list(holder.tail_lines), [])
        holder.poll_tail()
        holder.complete(holder.tail_file, "readable", ["new line"])
        self.assertEqual(list(holder.tail_lines), ["new line"])

    def test_clear_invalidates_lines_but_not_current_source_status(self):
        holder = _Harness()
        tail = holder.tail_file
        holder.poll_tail()
        holder.clear_tail()
        holder.complete(tail, "unavailable", ["late old line"])
        self.assertIn("temporarily unavailable", holder.tail_info.value)
        self.assertEqual(list(holder.tail_lines), [])
        holder.poll_tail()
        holder.complete(tail, "readable", ["new line"])
        self.assertIn("Monitoring read-only", holder.tail_info.value)
        self.assertEqual(list(holder.tail_lines), ["new line"])

    def test_czech_status_metadata_is_updated_after_recovery(self):
        holder = _Harness()
        self.language = "cs"
        holder.choose_tail_file()
        self.assertIn("Ověřuji čtení protokolu", holder.tail_info.value)
        tail = holder.tail_file
        holder.complete(tail, "unavailable", [])
        self.assertIn("dočasně nedostupný", holder.tail_info.value)
        holder.poll_tail()
        holder.complete(tail, "readable", [])
        self.assertIn("Sledování pouze ke čtení", holder.tail_info.value)
        self.assertNotIn("nedostupný", holder.tail_info.czech)
