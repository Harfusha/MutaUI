"""User-defined native labels must participate in consent and replacement identity."""

from copy import deepcopy
from types import MappingProxyType
from unittest import TestCase

from mutaui.adapters.mutagen_client import (
    MutagenClient,
    MutagenError,
    session_preflight_fingerprint,
)
from mutaui.adapters.session_validation import known_session_fields_problem
from mutaui.services.action_planner import ActionPlanner
from mutaui.services.reconfiguration import native_config_fingerprint
from mutaui.services.session_fingerprint import (
    RUNTIME_SESSION_FIELDS,
    without_runtime_session_fields,
)


def _row(identifier="sync-exact", **labels):
    return {
        "identifier": identifier,
        "paused": False,
        "status": 6,
        "alpha": {"path": "alpha", "protocol": 0, "connected": True, "files": 4},
        "beta": {"path": "beta", "protocol": 0, "connected": True, "files": 4},
        "labels": labels,
    }


class _Client(MutagenClient):
    def __init__(self, *rows):
        # Use the actual public execute/execute_many methods and actual plan
        # admission. No real binary, process, daemon or filesystem.
        self.action_planner = ActionPlanner(now=lambda: 1.0)
        self.rows = {row["identifier"]: deepcopy(row) for row in rows}
        self.calls = []
        self.list_reads = 0

    def list_sessions(self, area):
        self.list_reads += 1
        return [deepcopy(row) for row in self.rows.values()]

    def command(self, arguments, *, timeout):
        self.calls.append(tuple(arguments))
        if arguments[1] == "pause":
            for identifier in arguments[2:]:
                self.rows[identifier]["paused"] = True
        elif arguments[1] == "terminate":
            for identifier in arguments[2:]:
                del self.rows[identifier]
        else:
            raise AssertionError(arguments)
        return "ok"


class LabelFingerprintAuthorityTests(TestCase):
    def test_native_labels_matching_every_runtime_key_remain_identity(self):
        for key in sorted(RUNTIME_SESSION_FIELDS):
            with self.subTest(key=key):
                missing, first, second = _row(), _row(**{key: "A"}), _row(**{key: "B"})
                # Actual native row validator accepts the string label map.
                self.assertIsNone(known_session_fields_problem(first))
                self.assertIsNone(known_session_fields_problem(second))
                for fingerprint in (
                    lambda row: session_preflight_fingerprint([row]),
                    native_config_fingerprint,
                ):
                    self.assertNotEqual(fingerprint(missing), fingerprint(first))
                    self.assertNotEqual(fingerprint(first), fingerprint(second))
                self.assertEqual(without_runtime_session_fields(first)["labels"], {key: "A"})

    def test_runtime_counters_and_label_order_do_not_invalidate_review(self):
        first = _row(status="řádek", files="editor", owner="same")
        second = deepcopy(first)
        second["labels"] = {"owner": "same", "files": "editor", "status": "řádek"}
        second["status"] = 7
        second["alpha"].update({"files": 999, "connected": False, "scanned": False})
        second["future"] = {"status": "runtime", "stable": "same"}
        first["future"] = {"status": "old runtime", "stable": "same"}
        self.assertEqual(
            session_preflight_fingerprint([first]), session_preflight_fingerprint([second])
        )
        self.assertEqual(native_config_fingerprint(first), native_config_fingerprint(second))
        frozen = {**first, "labels": MappingProxyType(first["labels"])}
        self.assertEqual(native_config_fingerprint(frozen), native_config_fingerprint(first))
        self.assertEqual(
            session_preflight_fingerprint([frozen]), session_preflight_fingerprint([first])
        )
        self.assertEqual(without_runtime_session_fields(first)["future"], {"stable": "same"})
        distinct = deepcopy(first)
        distinct["labels"]["owner"] = "changed"
        self.assertNotEqual(native_config_fingerprint(first), native_config_fingerprint(distinct))
        self.assertNotEqual(
            session_preflight_fingerprint([first]), session_preflight_fingerprint([distinct])
        )

    def test_single_public_command_refuses_changed_label_before_dispatch(self):
        old = _row(status="A")
        for action in ("pause", "terminate"):
            with self.subTest(action=action):
                current = _row(status="B")
                client = _Client(current)
                expected = session_preflight_fingerprint([old])
                with self.assertRaisesRegex(
                    MutagenError, "changed after its action preview; no command ran"
                ):
                    client.execute(
                        "sync", action, "sync-exact", operator_consent=True,
                        expected_preflight_fingerprint=expected,
                    )
                self.assertEqual(client.list_reads, 1)
                self.assertEqual(client.calls, [])
                self.assertEqual(client.action_planner.audit[-1].decision, "stale")
                self.assertIn("sync-exact", client.rows)

    def test_bulk_refuses_changed_label_without_dispatching_any_session(self):
        first, second = _row("a", files="first"), _row("b", connected="before")
        client = _Client(first, _row("b", connected="after"))
        with self.assertRaisesRegex(
            MutagenError, "changed after its action preview; no command ran"
        ):
            client.execute_many(
                "sync", "pause", ["a", "b"], operator_consent=True,
                expected_preflight_fingerprint=session_preflight_fingerprint([first, second]),
            )
        self.assertEqual(client.calls, [])
        self.assertEqual(client.list_reads, 1)
        self.assertFalse(client.rows["a"]["paused"])
        self.assertFalse(client.rows["b"]["paused"])

    def test_public_command_still_accepts_unchanged_labels_and_changing_runtime(self):
        old = _row(status="label")
        current = deepcopy(old)
        current["status"] = 7
        current["alpha"]["files"] = 500
        client = _Client(current)
        result = client.execute(
            "sync", "pause", "sync-exact", operator_consent=True,
            expected_preflight_fingerprint=session_preflight_fingerprint([old]),
        )
        self.assertEqual(result, "ok")
        self.assertEqual(client.calls, [("sync", "pause", "sync-exact")])
        self.assertEqual(client.list_reads, 2)
        self.assertTrue(client.rows["sync-exact"]["paused"])
