"""Synthetic CLI scope lifecycle: no executable, actual CLI, Qt widget or user path."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.ui.controllers import onboarding_controller as onboarding
from mutaui.ui.controllers import session_table_controller as table
from mutaui.ui.controllers import snapshot_controller as polling
from mutaui.ui.controllers import settings_bundle_controller as settings


A = "synthetic-cli-a"
B = "synthetic-cli-b"


def observed(binary, ids=()):
    return SimpleNamespace(
        binary=binary, daemon=True, sessions_stale=False,
        sync_status="fresh", forward_status="fresh",
        sync_observed_at=datetime.now(UTC), forward_observed_at=datetime.now(UTC),
        sync=[{"identifier": identifier} for identifier in ids], forward=[],
    )


class FakeTable:
    def model(self):
        return SimpleNamespace(row_for_identifier=lambda _identifier: 0)

    def selectRow(self, _row):
        pass


class FakeWindow(
    onboarding.OnboardingMixin, polling.SnapshotLifecycleMixin,
    table.SessionTableMixin, settings.SettingsBundleMixin,
):
    def __init__(self, *, initial=False):
        self.demo = False
        self.client = SimpleNamespace(binary=A)
        self.action_planner = SimpleNamespace(has_active_mutations=lambda: False)
        self.conf = {"binary": A}
        self._onboarding_pending_client = None
        self.pending_poll = self.pending_action = False
        self._initial_refresh_pending = initial
        self._refresh_again = False
        self._refresh_generation = 0
        self._version_cache = ("old-version", 123.0, A)
        self._table_signatures = {"old": ("old",)}
        self.poll_backoff = SimpleNamespace(
            can_retry=lambda _force: True, observe=lambda _healthy: None
        )
        self.adaptive_policy = SimpleNamespace()
        self.binary_input = A
        self.binary_edit = SimpleNamespace(
            text=lambda: self.binary_input,
            setText=lambda value: setattr(self, "binary_input", value),
        )
        for name in ("interval_input", "fast_interval_input", "idle_interval_input", "quiet_after_input"):
            setattr(self, name, SimpleNamespace(value=lambda: 5))
        for name in ("eco_tray_input", "tray_input", "alert_input", "adaptive_input"):
            setattr(self, name, SimpleNamespace(isChecked=lambda: False))
        for name in ("metric_interval_input", "new_sync_profile_input", "theme_input", "language_input"):
            setattr(self, name, SimpleNamespace(currentData=lambda: "synthetic"))
        self._pending_launch_requests = []
        self.snapshot = observed(A, ("a-id",))
        self.jobs, self.applied, self.errors, self.routes = [], [], [], []
        self.completions = 0
        self.status_messages = []
        self.sync_table = FakeTable()
        self.forward_table = FakeTable()

    def select_cli(self, binary):
        self._onboarding_pending_client = SimpleNamespace(binary=binary)

    def submit(self, work, on_result=None, on_error=None, on_done=None):
        self.jobs.append(SimpleNamespace(result=on_result, error=on_error, done=on_done))

    def apply_snapshot(self, snap, *, generation=None):
        self.applied.append((snap.binary, generation))
        self.snapshot = snap

    def report_refresh_error(self, message):
        self.errors.append(message)

    def _complete_pending_launch_requests(self):
        self.completions += 1
        super()._complete_pending_launch_requests()

    def showNormal(self):
        pass

    def raise_(self):
        pass

    def activateWindow(self):
        pass

    def set_page(self, _page):
        pass

    def refresh_detail(self, kind):
        self.routes.append((kind, self.current_id))

    def focus_session_from_navigator(self, _kind, _identifier):
        return True

    def statusBar(self):
        return SimpleNamespace(showMessage=lambda text, _duration: self.status_messages.append(text))

    def apply_theme(self, _theme):
        pass

    def apply_ui_language(self, _language):
        pass

    def update_polling_mode(self):
        pass

    def add_log(self, _message):
        pass


class CliScopeOwnershipTest(unittest.TestCase):
    def setUp(self):
        self.writes, self.notices = [], []
        self.write_fails = False

        target = object()
        revision = "a" * 64

        def load_reviewed(path, conf, *, demo):
            self.assertIs(path, target)
            self.assertFalse(demo)
            return dict(conf), revision

        def write_reviewed(path, conf, *, expected_sha256):
            self.assertIs(path, target)
            self.assertEqual(expected_sha256, revision)
            write(conf)

        def write(conf):
            self.writes.append(dict(conf))
            if self.write_fails:
                raise OSError("synthetic read-only")

        for patcher in (
            patch.object(onboarding, "write_settings", write),
            patch.object(onboarding, "active_language", lambda: "en"),
            patch.object(polling, "MutagenClient", lambda binary, **_kw: SimpleNamespace(binary=binary)),
            patch.object(settings, "MutagenClient", lambda binary, **_kw: SimpleNamespace(binary=binary)),
            patch.object(settings, "settings_path", return_value=target),
            patch.object(settings, "_load_reviewed_session_settings", load_reviewed),
            patch.object(settings, "write_settings_if_unchanged", write_reviewed),
            patch.object(settings, "active_language", lambda: "en"),
            patch.object(settings, "QMessageBox", SimpleNamespace(
                warning=lambda _parent, title, text: self.notices.append((title, text)),
                critical=lambda _parent, title, text: self.notices.append((title, text)),
            )),
            patch.object(table, "active_language", lambda: "en"),
            patch.object(table, "QMessageBox", SimpleNamespace(
                information=lambda _parent, title, text: self.notices.append((title, text))
            )),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_onboarding_replaces_cli_only_after_save_and_discards_old_active_poll(self):
        w = FakeWindow()
        w.refresh(force=True)
        old = w.jobs[0]
        w.select_cli(B)
        self.assertTrue(w.complete_onboarding())
        w.handle_launch_request({"command": "open_session", "session_id": "b-id"})
        old.result(observed(A, ("a-id",)))
        old.error("obsolete error")
        old.done()
        self.assertEqual(self.writes, [{"binary": B, "onboarding_completed": True}])
        self.assertEqual(w.client.binary, B)
        self.assertEqual(w._version_cache, ("", 0.0, ""))
        self.assertEqual(w._table_signatures, {})
        self.assertEqual(w.applied, [])
        self.assertEqual(w.errors, [])
        self.assertEqual(w.completions, 0)
        self.assertEqual(w.routes, [])
        self.assertEqual(self.notices, [])
        self.assertEqual(len(w.jobs), 2)
        self.assertEqual(w._pending_launch_requests, [{"command": "open_session", "session_id": "b-id"}])
        current = w.jobs[1]
        current.result(observed(B, ("b-id",))); current.done()
        self.assertEqual(w.applied, [(B, w._refresh_generation)])
        self.assertEqual(w.routes, [("sync", "b-id")])
        self.assertEqual(w.completions, 1)
        self.assertEqual(w._pending_launch_requests, [])

    def test_refresh_defensively_pins_binary_even_if_client_replaced_without_force(self):
        w = FakeWindow()
        w.refresh(force=True); old = w.jobs[0]
        w.client = SimpleNamespace(binary=B)
        old.result(observed(A, ("a-id",)))
        old.error("old binary error")
        old.done()
        self.assertEqual(w.applied, [])
        self.assertEqual(w.errors, [])
        self.assertEqual(w.completions, 0)
        self.assertEqual(len(w.jobs), 2)
        current = w.jobs[1]
        current.result(observed(B, ("b-id",))); current.done()
        self.assertEqual(w.applied, [(B, w._refresh_generation)])
        self.assertEqual(w.completions, 1)

    def test_old_readable_snapshot_cannot_route_under_new_selected_cli(self):
        w = FakeWindow()
        w.client = SimpleNamespace(binary=B)
        self.assertFalse(w._has_authoritative_session_lists())
        w.handle_launch_request({"command": "open_session", "session_id": "a-id"})
        self.assertEqual(w.routes, [])
        self.assertEqual(len(w.jobs), 1)
        current = w.jobs[0]
        current.result(observed(B, ("a-id",))); current.done()
        self.assertEqual(w.routes, [("sync", "a-id")])

    def test_aba_cli_generation_changed_even_if_final_binary_matches_old(self):
        w = FakeWindow()
        w.refresh(force=True); old = w.jobs[0]
        first_generation = w._refresh_generation
        for binary in (B, A):
            w.select_cli(binary)
            self.assertTrue(w.complete_onboarding())
        self.assertGreater(w._refresh_generation, first_generation)
        self.assertTrue(w.snapshot.sessions_stale)
        w.handle_launch_request({"command": "open_session", "session_id": "a-id"})
        self.assertEqual(w.routes, [], "old A snapshot cannot authorize final A before receipt")
        old.result(observed(A, ("old-a",))); old.done()
        self.assertEqual(w.applied, [])
        self.assertEqual(w.completions, 0)
        self.assertEqual(len(w.jobs), 2, "one latest follow-up, no discarded intermediate probe")
        w.jobs[-1].result(observed(A, ("a-id",))); w.jobs[-1].done()
        self.assertEqual(w.applied, [(A, w._refresh_generation)])
        self.assertEqual(w.routes, [("sync", "a-id")])

    def test_settings_aba_also_invalidates_old_scope_before_latest_receipt(self):
        w = FakeWindow()
        w.refresh(force=True)
        old = w.jobs[0]
        for binary in (B, A):
            w.binary_edit.setText(binary)
            w.save_settings()
        self.assertTrue(w.snapshot.sessions_stale)
        self.assertEqual(w.client.binary, A)
        w.handle_launch_request({"command": "open_session", "session_id": "a-id"})
        self.assertEqual(w.routes, [])
        old.result(observed(A, ("a-id",))); old.done()
        self.assertEqual(w.applied, [])
        self.assertEqual(len(w.jobs), 2)
        w.jobs[1].result(observed(A, ("a-id",))); w.jobs[1].done()
        self.assertEqual(w.routes, [("sync", "a-id")])

    def test_settings_same_binary_keeps_authority_while_existing_refresh_runs(self):
        w = FakeWindow()
        w.binary_edit.setText(A)
        w.save_settings()
        self.assertFalse(w.snapshot.sessions_stale)
        self.assertTrue(w._has_authoritative_session_lists())
        self.assertEqual(len(w.jobs), 1)
        w.jobs[0].result(observed(A)); w.jobs[0].done()
        self.assertEqual(w.completions, 1)

    def test_initial_timer_needs_no_duplicate_probe_after_selected_cli_saved(self):
        w = FakeWindow(initial=True)
        w.select_cli(B)
        self.assertTrue(w.complete_onboarding())
        self.assertEqual(w.jobs, [])
        self.assertEqual(w._version_cache, ("", 0.0, ""))
        w._start_initial_refresh()
        self.assertEqual(len(w.jobs), 1)
        w.jobs[0].result(observed(B)); w.jobs[0].done()
        self.assertEqual(w.applied, [(B, w._refresh_generation)])

    def test_new_cli_probes_immediately_when_initial_timer_already_consumed(self):
        w = FakeWindow()
        w.select_cli(B)
        self.assertTrue(w.complete_onboarding())
        self.assertEqual(len(w.jobs), 1)
        w.jobs[0].error("current error"); w.jobs[0].done()
        self.assertEqual(w.errors, ["current error"])
        self.assertEqual(w.completions, 1)

    def test_same_binary_replacement_preserves_active_read_and_no_extra_probe(self):
        w = FakeWindow()
        w.refresh(force=True); old = w.jobs[0]
        w.select_cli(A)
        self.assertTrue(w.complete_onboarding())
        self.assertEqual(w._version_cache, ("old-version", 123.0, A))
        old.result(observed(A)); old.done()
        self.assertEqual(len(w.jobs), 1)
        self.assertEqual(w.applied, [(A, w._refresh_generation)])
        self.assertEqual(w.completions, 1)

    def test_failed_durable_settings_keeps_old_scope_without_probe(self):
        w = FakeWindow()
        self.write_fails = True
        w.select_cli(B)
        self.assertFalse(w.complete_onboarding())
        self.assertEqual(w.client.binary, A)
        self.assertEqual(w.conf, {"binary": A})
        self.assertEqual(w._version_cache, ("old-version", 123.0, A))
        self.assertEqual(w.jobs, [])
        self.assertTrue(w.status_messages)

    def test_failed_settings_write_keeps_existing_scope_and_does_not_probe(self):
        w = FakeWindow()
        self.write_fails = True
        w.binary_edit.setText(B)
        w.save_settings()
        self.assertEqual(w.client.binary, A)
        self.assertEqual(w.conf, {"binary": A})
        self.assertFalse(w.snapshot.sessions_stale)
        self.assertEqual(w.jobs, [])
        self.assertEqual(self.notices, [("Save Failed", "synthetic read-only")])

    def test_obsolete_generation_never_completes_pending_launch_as_current(self):
        w = FakeWindow()
        w.refresh(force=True); old = w.jobs[0]
        w._refresh_generation += 1
        old.result(observed(A)); old.error("obsolete generation"); old.done()
        self.assertEqual(w.applied, [])
        self.assertEqual(w.errors, [])
        self.assertEqual(w.completions, 0)

    def test_same_binary_fresh_and_demo_routes_keep_existing_authority(self):
        w = FakeWindow()
        self.assertTrue(w._has_authoritative_session_lists())
        w.snapshot.sessions_stale = True
        self.assertFalse(w._has_authoritative_session_lists())
        w.demo = True
        w.client = SimpleNamespace(binary=B)
        self.assertTrue(w._has_authoritative_session_lists())


if __name__ == "__main__":
    unittest.main()
