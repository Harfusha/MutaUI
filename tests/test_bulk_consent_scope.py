"""Synthetic bulk consent ownership, no actual Mutagen CLI or user session."""

from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.adapters.mutagen_client import session_preflight_fingerprint
from mutaui.ui.controllers import session_actions_controller as controller


A = "synthetic-cli-a"
B = "synthetic-cli-b"
GROUP_A = "synthetic-group-a"
GROUP_B = "synthetic-group-b"
CONTEXT = "Mutagen action context changed during preflight. Review it again."


def session(identifier="session-a", *, group=GROUP_A):
    return {
        "identifier": identifier, "name": identifier, "group": group,
        "paused": False, "status": "watching",
        "configuration": {"mode": "two-way-safe"},
        "alpha": {"path": "/synthetic-a", "files": 4},
        "beta": {"path": "/synthetic-b"},
    }


class Selector:
    def __init__(self):
        self.key = GROUP_A

    def currentData(self):
        return self.key

    def currentText(self):
        return self.key


class Host(controller.SessionActionsMixin):
    def __init__(self):
        self.demo = False
        self.pending_action = False
        self._shutdown_pending = False
        self.client = SimpleNamespace(binary=A)
        self.action_planner = object()
        self.snapshot = SimpleNamespace(binary=A, sync=[session()], forward=[])
        self.server_selector = Selector()
        self.jobs, self.calls, self.errors, self.logs, self.refreshes = [], [], [], [], []

    def server_targets(self, kind, scope):
        rows = getattr(self.snapshot, kind)
        if scope == "all":
            return list(rows)
        return [row for row in rows if row["group"] == self.server_selector.currentData()]

    def submit(self, work, on_result, on_error=None, on_done=None):
        self.jobs.append(SimpleNamespace(work=work, result=on_result, error=on_error, done=on_done))

    def report_error(self, message):
        self.errors.append(message)

    def add_log(self, message):
        self.logs.append(message)

    def refresh(self, *, force=False):
        self.refreshes.append(force)

    def run(self, job):
        try:
            result = job.work()
        except Exception as exc:
            job.error(str(exc))
        else:
            job.result(result)
        finally:
            job.done()


class BulkConsentScopeTest(unittest.TestCase):
    def setUp(self):
        self.host = h = Host()
        self.prompts, self.typed_prompts, self.notices, self.clones = [], [], [], []
        self.on_prompt = lambda: None
        self.answer = 1
        self.typed_answer = ("TERMINATE", True)
        self.clone_binary = None
        self.on_execute = lambda: None

        def question(_parent, _title, text, *_args):
            self.prompts.append(text)
            self.on_prompt()
            return self.answer

        def get_text(_parent, _title, text):
            self.typed_prompts.append(text)
            self.on_prompt()
            return self.typed_answer

        def client(binary, *, action_planner):
            obj = SimpleNamespace(binary=self.clone_binary or binary, planner=action_planner)
            def execute(kind, action, ids, **kwargs):
                h.calls.append((obj.binary, obj.planner, kind, action, ids, kwargs))
                self.on_execute()
                return "synthetic receipt"
            obj.execute_many = execute
            self.clones.append(obj)
            return obj

        box = SimpleNamespace(
            StandardButton=SimpleNamespace(Yes=1, No=2),
            question=question,
            warning=lambda *_args: self.notices.append("warning"),
            information=lambda *_args: self.notices.append("information"),
        )
        for patcher in (
            patch.object(controller, "QMessageBox", box),
            patch.object(controller, "QInputDialog", SimpleNamespace(getText=get_text)),
            patch.object(controller, "MutagenClient", client),
            patch.object(controller, "active_language", lambda: "en"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def assert_rejected(self):
        self.assertEqual(self.host.jobs, [])
        self.assertEqual(self.host.calls, [])
        self.assertEqual(self.host.errors, [CONTEXT])

    def test_exact_stable_review_ignores_runtime_only_churn_and_never_adds_new_ids(self):
        h = self.host
        reviewed = session_preflight_fingerprint(h.snapshot.sync)
        def change():
            h.snapshot.sync[0]["status"] = "scanning"
            h.snapshot.sync[0]["alpha"]["files"] = 99
            h.snapshot.sync.append(session("new-unreviewed"))
            h.server_selector.key = GROUP_B  # All scope deliberately ignores this selector.
        self.on_prompt = change
        h.bulk_action("sync", "pause", "all")
        self.assertEqual(len(h.jobs), 1)
        self.assertIn("session-a", self.prompts[0])
        self.assertNotIn("new-unreviewed", self.prompts[0])
        h.run(h.jobs[0])
        self.assertEqual(len(h.calls), 1)
        binary, planner, kind, action, ids, kwargs = h.calls[0]
        self.assertEqual((binary, planner, kind, action, ids), (A, h.action_planner, "sync", "pause", ["session-a"]))
        self.assertEqual(kwargs, {"operator_consent": True, "expected_preflight_fingerprint": reviewed})
        self.assertFalse(h.pending_action)

    def test_mutated_stable_configuration_during_modal_requires_new_review(self):
        h = self.host
        self.on_prompt = lambda: h.snapshot.sync[0]["configuration"].update(mode="one-way-safe")
        h.bulk_action("sync", "pause")
        self.assert_rejected()

    def test_disappearing_reviewed_id_requires_new_review(self):
        h = self.host
        self.on_prompt = lambda: h.snapshot.sync.clear()
        h.bulk_action("sync", "pause")
        self.assert_rejected()

    def test_client_aba_identity_during_modal_is_not_equivalent_owner(self):
        h = self.host
        def switch():
            h.client = SimpleNamespace(binary=B)
            h.client = SimpleNamespace(binary=A)
        self.on_prompt = switch
        h.bulk_action("sync", "pause")
        self.assert_rejected()

    def test_planner_change_during_modal_requires_new_review(self):
        h = self.host
        self.on_prompt = lambda: setattr(h, "action_planner", object())
        h.bulk_action("sync", "pause")
        self.assert_rejected()

    def test_group_scope_changed_during_confirmation_never_submits_old_ids(self):
        h = self.host
        self.on_prompt = lambda: setattr(h.server_selector, "key", GROUP_B)
        h.bulk_action("sync", "pause", "server")
        self.assert_rejected()

    def test_concurrent_pending_action_while_modal_open_is_not_cleared_or_duplicated(self):
        h = self.host
        self.on_prompt = lambda: setattr(h, "pending_action", True)
        h.bulk_action("sync", "pause")
        self.assert_rejected()
        self.assertTrue(h.pending_action)

    def test_foreign_readable_snapshot_cannot_open_confirmation_for_selected_cli(self):
        h = self.host
        h.snapshot.binary = B
        h.bulk_action("sync", "pause")
        self.assertEqual(self.prompts, [])
        self.assert_rejected()

    def test_worker_owner_change_after_queue_rejects_before_native_execution(self):
        h = self.host
        h.bulk_action("sync", "pause")
        self.assertEqual(len(h.jobs), 1)
        h.client = SimpleNamespace(binary=B)
        h.run(h.jobs[0])
        self.assertEqual(h.calls, [])
        self.assertEqual(h.errors, [CONTEXT])
        self.assertFalse(h.pending_action)
        self.assertEqual(h.refreshes, [True])

    def test_worker_does_not_read_qt_selector_and_navigation_does_not_revoke_dispatched_intent(self):
        h = self.host
        h.bulk_action("sync", "pause", "server")
        self.assertEqual(len(h.jobs), 1)
        h.server_selector.key = GROUP_B
        h.server_selector.currentData = lambda: self.fail("worker must not read Qt selection")
        self.on_execute = lambda: setattr(h, "client", SimpleNamespace(binary=B))
        h.run(h.jobs[0])
        self.assertEqual(len(h.calls), 1)
        self.assertEqual(h.calls[0][0], A)
        self.assertEqual(h.calls[0][4], ["session-a"])
        self.assertEqual(h.errors, [])
        self.assertTrue(any("submitted" in log for log in h.logs))

    def test_clone_resolves_to_different_binary_never_submits(self):
        self.clone_binary = B
        self.host.bulk_action("sync", "pause")
        self.assert_rejected()

    def test_typed_destructive_confirmation_exact_and_frozen_target(self):
        h = self.host
        self.typed_answer = ("terminate", True)
        h.bulk_action("sync", "terminate", "server")
        self.assertEqual(h.jobs, [])
        self.assertEqual(len(self.typed_prompts), 1)
        self.typed_answer = ("TERMINATE", True)
        h.bulk_action("sync", "terminate", "server")
        self.assertEqual(len(h.jobs), 1)
        h.run(h.jobs[0])
        self.assertEqual(h.calls[0][2:5], ("sync", "terminate", ["session-a"]))
        self.assertTrue(h.calls[0][5]["operator_consent"])

    def test_typed_confirmation_does_not_reauthorize_changed_owner(self):
        h = self.host
        self.on_prompt = lambda: setattr(h, "client", SimpleNamespace(binary=B))
        self.typed_answer = ("TERMINATE", True)
        h.bulk_action("sync", "terminate", "server")
        self.assertEqual(len(self.typed_prompts), 1)
        self.assert_rejected()

    def test_queued_clone_binary_change_cannot_execute(self):
        h = self.host
        h.bulk_action("sync", "pause")
        self.assertEqual(len(h.jobs), 1)
        self.clones[0].binary = B
        h.run(h.jobs[0])
        self.assertEqual(h.calls, [])
        self.assertEqual(h.errors, [CONTEXT])
        self.assertFalse(h.pending_action)

    def test_cancel_does_not_submit_or_change_pending_state(self):
        self.answer = 2
        self.host.bulk_action("sync", "pause")
        self.assertEqual(self.host.jobs, [])
        self.assertEqual(self.clones, [])
        self.assertFalse(self.host.pending_action)
        self.assertEqual(self.host.errors, [])


if __name__ == "__main__":
    unittest.main()
