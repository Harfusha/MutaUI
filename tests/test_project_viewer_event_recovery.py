"""Watcher and periodic checks must both recover a failed initial project read."""

from pathlib import Path
from types import MethodType, SimpleNamespace
import unittest

from mutaui.ui.project_viewer import NativeProjectViewerDialog


class _Timer:
    def __init__(self) -> None:
        self.starts = 0
        self.stops = 0

    def start(self) -> None:
        self.starts += 1

    def stop(self) -> None:
        self.stops += 1


def _viewer():
    # No actual file, timer, thread, process or Qt window is used here.
    holder = SimpleNamespace(
        _closed=False,
        _loading=False,
        _loading_path=Path("synthetic-project.yml"),
        _external_dirty=False,
        _watch_available=False,
        _watch_generation=17,
        current=None,
        baseline=None,
        _refresh_timer=_Timer(),
        _poll_timer=_Timer(),
        calls=[],
    )
    holder._load_project = lambda path, *, purpose: holder.calls.append(("load", path, purpose))
    holder.refresh_project = lambda *, external: holder.calls.append(("refresh", external))
    for name in (
        "_watch_ready", "_watch_changed", "_schedule_external_refresh",
        "_schedule_dirty_rescan", "_refresh_external_change", "_poll_project",
    ):
        setattr(holder, name, MethodType(getattr(NativeProjectViewerDialog, name), holder))
    return holder


class ProjectViewerEventRecoveryTests(unittest.TestCase):
    def test_registration_rechecks_initial_path_even_after_polling_stops(self):
        viewer = _viewer()
        viewer._watch_ready(17)
        viewer._watch_ready(17)
        self.assertTrue(viewer._watch_available)
        self.assertEqual(viewer._poll_timer.stops, 1)
        self.assertEqual(viewer._refresh_timer.starts, 1)
        viewer._refresh_external_change()
        self.assertEqual(viewer.calls, [("load", viewer._loading_path, "initial")])

    def test_exact_watcher_change_recovers_failed_initial_read(self):
        viewer = _viewer()
        viewer._watch_available = True
        viewer._watch_changed(16)
        self.assertEqual(viewer._refresh_timer.starts, 0)
        viewer._watch_changed(17)
        self.assertEqual(viewer._refresh_timer.starts, 1)
        viewer._refresh_external_change()
        self.assertEqual(viewer.calls, [("load", viewer._loading_path, "initial")])

    def test_dirty_during_failed_initial_read_is_rechecked_once(self):
        viewer = _viewer()
        viewer._loading = True
        viewer._watch_ready(17)
        self.assertTrue(viewer._external_dirty)
        self.assertEqual(viewer._refresh_timer.starts, 0)
        viewer._loading = False
        self.assertTrue(viewer._schedule_dirty_rescan())
        self.assertFalse(viewer._schedule_dirty_rescan())
        self.assertEqual(viewer._refresh_timer.starts, 1)
        viewer._refresh_external_change()
        self.assertEqual(viewer.calls, [("load", viewer._loading_path, "initial")])

    def test_loaded_project_uses_ordinary_external_refresh(self):
        viewer = _viewer()
        viewer.current = SimpleNamespace(path=viewer._loading_path)
        viewer.baseline = viewer.current
        viewer._refresh_external_change()
        self.assertEqual(viewer.calls, [("refresh", True)])

    def test_known_baseline_without_current_uses_same_fallback_purpose(self):
        viewer = _viewer()
        viewer.baseline = SimpleNamespace(path=viewer._loading_path)
        viewer._refresh_external_change()
        self.assertEqual(viewer.calls, [("load", viewer._loading_path, "external")])

    def test_no_path_closed_and_currently_loading_remain_safe(self):
        no_path = _viewer()
        no_path._loading_path = None
        no_path._refresh_external_change()
        self.assertEqual(no_path.calls, [])
        closed = _viewer()
        closed._closed = True
        closed._refresh_external_change()
        self.assertEqual(closed.calls, [])
        loading = _viewer()
        loading._loading = True
        loading._refresh_external_change()
        self.assertTrue(loading._external_dirty)
        self.assertEqual(loading.calls, [])

    def test_existing_periodic_recovery_path_is_unchanged(self):
        viewer = _viewer()
        viewer._poll_project()
        self.assertEqual(viewer.calls, [("load", viewer._loading_path, "initial")])
