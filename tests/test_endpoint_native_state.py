"""Endpoint presentation against native Mutagen 0.18.1 exported JSON shapes."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.services.endpoint_inspector import endpoint_view
from mutaui.ui.controllers import servers_endpoints_controller as controller
from mutaui.ui.controllers.servers_endpoints_controller import ServersEndpointsMixin


class Widget:
    def __init__(self):
        self.english = ""
        self.czech = ""
        self.visible = False
        self.value = None
        self.tooltip = ""

    def setToolTip(self, text):
        self.tooltip = text

    def hide(self):
        self.visible = False

    def show(self):
        self.visible = True

    def setValue(self, value):
        self.value = value


def card():
    return {
        name: Widget() for name in
        ("title", "address", "conn", "stats", "issues", "progress", "stage")
    }


NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz)


class Host(ServersEndpointsMixin):
    def __init__(self, alpha, beta, *, kind="sync", demo=False, fresh=True, observed=NOW):
        self.demo = demo
        self.endpoint_combo = SimpleNamespace(currentData=lambda: (kind, "exact-session"))
        self.endpoint_status = Widget()
        self.endpoint_session_info = Widget()
        self.endpoint_cards = {"left": card(), "right": card()}
        if kind == "sync":
            sync = [{"identifier": "exact-session", "name": "synthetic",
                     "paused": False, "status": 6, "alpha": alpha, "beta": beta}]
            forward = []
        else:
            sync = []
            forward = [{"identifier": "exact-session", "name": "synthetic",
                        "paused": False, "status": 3, "source": alpha, "destination": beta,
                        "openConnections": 0, "totalConnections": 0,
                        "totalInboundData": 0, "totalOutboundData": 0}]
        state = "fresh" if fresh else "stale"
        self.snapshot = SimpleNamespace(
            sync=sync, forward=forward, daemon=True, sync_status=state, forward_status=state,
            sync_observed_at=observed, forward_observed_at=observed,
        )


def sync_endpoint(*, connected=True, scanned=True, **extra):
    result = {"protocol": 0, "path": "/synthetic", "connected": connected}
    # Native embedded EndpointState is omitted completely while disconnected.
    if connected:
        result["scanned"] = scanned
    result.update(extra)
    return result


class NativeEndpointStateTests(unittest.TestCase):
    def setUp(self):
        def localized(widget, english, *, czech=None):
            widget.english = english
            widget.czech = controller.translate_text(english, "cs") if czech is None else czech

        overrides = patch.multiple(
            controller, set_localized_text=localized,
            set_themed_style=lambda *_args: None, datetime=Clock,
        )
        self.addCleanup(overrides.stop)
        overrides.start()

    def render(self, alpha, beta=None, **kwargs):
        host = Host(alpha, beta or sync_endpoint(), **kwargs)
        host.update_endpoint_details()
        return host, host.endpoint_cards["left"]

    def test_scanned_native_zero_omissions_are_confirmed_zero(self):
        raw = sync_endpoint()
        view = endpoint_view(raw, "ALPHA")
        self.assertEqual((view.files, view.directories, view.symlinks, view.total_file_size),
                         (0, 0, 0, 0))
        _, widgets = self.render(raw)
        self.assertIn("Files: 0", widgets["stats"].english)
        self.assertIn("Total file size: 0 B", widgets["stats"].english)
        self.assertIn("Soubory: 0", widgets["stats"].czech)
        self.assertIn("Scan issues: 0", widgets["issues"].english)
        self.assertIn("No active file transfer", widgets["stage"].english)
        self.assertFalse(widgets["progress"].visible)

    def test_disconnected_native_state_is_not_zero_health_or_transfer_absence(self):
        raw = sync_endpoint(connected=False)
        view = endpoint_view(raw, "ALPHA")
        self.assertFalse(view.connected)
        self.assertIsNone(view.scanned)
        self.assertIsNone(view.scan_problems)
        self.assertIsNone(view.transition_problems)
        _, widgets = self.render(raw)
        self.assertEqual(widgets["conn"].english, "● Disconnected")
        self.assertIn("Scan issues: —", widgets["issues"].english)
        self.assertIn("Problémy kontroly: —", widgets["issues"].czech)
        self.assertEqual(widgets["stage"].english, "File transfer status unavailable for this endpoint.")
        self.assertEqual(widgets["stage"].czech,
                         "Stav přenosu souborů tohoto koncového bodu není dostupný.")
        self.assertFalse(widgets["progress"].visible)

    def test_disconnected_snapshot_does_not_expose_contradictory_stale_counts(self):
        raw = sync_endpoint(connected=False, scanned=True, files=99,
                            stagingProgress={"path": "stale", "receivedSize": 10, "expectedSize": 20})
        _, widgets = self.render(raw)
        self.assertIn("Scan complete: Unknown", widgets["stats"].english)
        self.assertIn("Files: —", widgets["stats"].english)
        self.assertNotIn("stale", widgets["stage"].english)
        self.assertFalse(widgets["progress"].visible)

    def test_missing_connected_is_unverified_not_disconnected(self):
        raw = {"protocol": 0, "path": "/synthetic", "scanned": True}
        view = endpoint_view(raw, "ALPHA")
        self.assertIsNone(view.connected)
        _, widgets = self.render(raw)
        self.assertEqual(widgets["conn"].english, "Connection unverified")
        self.assertEqual(widgets["conn"].czech, "Neověřené připojení")
        self.assertIn("Files: —", widgets["stats"].english)

    def test_missing_scanned_schema_does_not_infer_scan_or_transfer(self):
        raw = {"protocol": 0, "path": "/synthetic", "connected": True, "files": 4}
        _, widgets = self.render(raw)
        self.assertEqual(widgets["conn"].english, "● Connected")
        self.assertIn("Files: —", widgets["stats"].english)
        self.assertIn("Scan issues: —", widgets["issues"].english)
        self.assertIn("unavailable", widgets["stage"].english)

    def test_connected_not_yet_scanned_preserves_explicit_problem(self):
        raw = sync_endpoint(scanned=False, scanProblems=[{"path": "synthetic-error"}],
                            excludedScanProblems=2)
        _, widgets = self.render(raw)
        self.assertIn("Scan complete: No", widgets["stats"].english)
        self.assertIn("Files: —", widgets["stats"].english)
        self.assertIn("Scan issues: 3", widgets["issues"].english)
        self.assertIn("Transition issues: —", widgets["issues"].english)
        self.assertIn("No active file transfer", widgets["stage"].english)

    def test_actual_staging_zero_is_observed_not_unavailable(self):
        raw = sync_endpoint(stagingProgress={
            "path": "synthetic-file", "receivedSize": 0, "expectedSize": 128,
            "receivedFiles": 0, "expectedFiles": 2, "totalReceivedSize": 0,
        })
        _, widgets = self.render(raw)
        self.assertTrue(widgets["progress"].visible)
        self.assertEqual(widgets["progress"].value, 0)
        self.assertIn("Receiving: synthetic-file", widgets["stage"].english)
        self.assertIn("0 B / 128 B · 0/2", widgets["stage"].english)
        self.assertIn("Příjem: synthetic-file", widgets["stage"].czech)

    def test_partial_staging_never_invents_zero_received_or_progress(self):
        raw = sync_endpoint(stagingProgress={"path": "synthetic-file", "expectedSize": 128})
        _, widgets = self.render(raw)
        self.assertFalse(widgets["progress"].visible)
        self.assertIn("Receiving: synthetic-file", widgets["stage"].english)
        self.assertIn("— / 128 B · —/—", widgets["stage"].english)

    def test_invalid_counter_and_impossible_excluded_only_count_remain_unknown(self):
        raw = sync_endpoint(files=True, excludedScanProblems=3)
        view = endpoint_view(raw, "ALPHA")
        self.assertIsNone(view.files)
        self.assertIsNone(view.scan_problems)

    def test_incomplete_or_unknown_endpoint_identity_does_not_infer_zero(self):
        for identity in (
            {"path": "/synthetic"},
            {"protocol": 0},
            {"protocol": 77, "path": "/synthetic"},
            {"protocol": 1, "path": "/synthetic"},
            {"protocol": 0, "path": ""},
        ):
            with self.subTest(identity=identity):
                raw = {
                    **identity, "connected": True, "scanned": True, "files": 3,
                    "scanProblems": [{"path": "a"}], "excludedScanProblems": 2,
                }
                view = endpoint_view(raw, "ALPHA")
                self.assertEqual(view.files, 3)
                self.assertIsNone(view.directories)
                self.assertEqual(view.scan_problems, 3)
                self.assertIsNone(view.transition_problems)
                _, widgets = self.render(raw)
                self.assertIn("unavailable", widgets["stage"].english)
                self.assertIn("Directories: —", widgets["stats"].english)

    def test_known_remote_native_identity_permits_omission_zero(self):
        for protocol, host in ((1, "synthetic-ssh"), (11, "synthetic-container")):
            with self.subTest(protocol=protocol):
                raw = sync_endpoint(protocol=protocol, host=host)
                view = endpoint_view(raw, "ALPHA")
                self.assertEqual(view.files, 0)
                self.assertEqual(view.scan_problems, 0)
                _, widgets = self.render(raw)
                self.assertIn("No active file transfer", widgets["stage"].english)

    def test_demo_explicit_values_remain_visible_without_native_scanned_flag(self):
        raw = {"protocol": 0, "path": "/synthetic", "connected": True, "files": 7}
        host, widgets = self.render(raw, demo=True)
        self.assertIn("Simulated data", host.endpoint_status.english)
        self.assertIn("Files: 7", widgets["stats"].english)

    def test_forward_missing_connected_not_reported_as_disconnected(self):
        raw = {"protocol": 0, "endpoint": "tcp:localhost:1234"}
        other = {"protocol": 0, "endpoint": "tcp:localhost:2345", "connected": False}
        host, widgets = self.render(raw, other, kind="forward")
        self.assertEqual(widgets["conn"].english, "Connection unverified")
        self.assertEqual(host.endpoint_cards["right"]["conn"].english, "● Disconnected")
        self.assertFalse(widgets["stage"].visible)

    def test_sticky_fresh_transfer_expires_without_destroying_last_observed_counts(self):
        raw = sync_endpoint(stagingProgress={
            "path": "synthetic-file", "receivedSize": 2, "expectedSize": 4,
            "receivedFiles": 0, "expectedFiles": 1, "totalReceivedSize": 2,
        }, files=7)
        for observed, current, expected in (
            (NOW, True, "status from the local daemon"),
            (NOW - timedelta(seconds=60), True, "status from the local daemon"),
            (NOW - timedelta(seconds=60, microseconds=1), False, "Last known"),
            (NOW + timedelta(microseconds=1), False, "Unverified"),
            (NOW.replace(tzinfo=None), False, "Unverified"),
            ("bad clock", False, "Unverified"),
            (None, False, "Unverified"),
        ):
            with self.subTest(observed=observed):
                host, widgets = self.render(raw, observed=observed)
                self.assertIn(expected, host.endpoint_status.english)
                self.assertEqual(widgets["progress"].visible, current)
                self.assertEqual(widgets["conn"].english, "● Connected" if current else "Connection unverified")
                self.assertIn("Receiving:" if current else "Last reported transfer:", widgets["stage"].english)
                self.assertIn("2 B / 4 B", widgets["stage"].english)
                self.assertIn("Files: 7", widgets["stats"].english)

    def test_empty_endpoint_list_requires_two_current_receipts(self):
        host = Host(sync_endpoint(), sync_endpoint())
        host.snapshot.sync = []
        host.snapshot.forward = []
        host.endpoint_combo = SimpleNamespace(currentData=lambda: None)
        host.update_endpoint_details()
        self.assertEqual(host.endpoint_status.english, "The Mutagen daemon returned no sessions.")
        host.snapshot.forward_observed_at = NOW - timedelta(seconds=61)
        host.update_endpoint_details()
        self.assertIn("could not be verified", host.endpoint_status.english)

    def test_stale_transfer_is_labelled_last_reported_and_absent_is_not_current(self):
        raw = sync_endpoint(stagingProgress={
            "path": "synthetic-file", "receivedSize": 2, "expectedSize": 4,
            "receivedFiles": 0, "expectedFiles": 1, "totalReceivedSize": 2,
        })
        host, widgets = self.render(raw, sync_endpoint(), fresh=False)
        self.assertEqual(widgets["conn"].english, "Connection unverified")
        self.assertIn("Last reported transfer: synthetic-file", widgets["stage"].english)
        self.assertIn("Poslední hlášený přenos", widgets["stage"].czech)
        self.assertIn("unavailable", host.endpoint_cards["right"]["stage"].english)
        self.assertIn("Unverified status", host.endpoint_status.english)


    def test_paused_session_runtime_fields_are_unknown_in_both_languages(self):
        for kind in ("sync", "forward"):
            host, _ = self.render(sync_endpoint(connected=False), kind=kind)
            row = getattr(host.snapshot, kind)[0]
            row["paused"] = True
            for key in ("openConnections", "totalConnections", "totalOutboundData", "totalInboundData"):
                row.pop(key, None)
            host.update_endpoint_details()
            text = host.endpoint_session_info
            if kind == "sync":
                self.assertEqual(text.english, "Successful cycles: —    •    Conflicts: —")
                self.assertEqual(text.czech, "Úspěšné cykly: —    •    Konflikty: —")
            else:
                self.assertIn("Open connections: —    •    Total connections: —", text.english)
                self.assertIn("Data to destination: —    •    Back: —", text.english)
                self.assertIn("Otevřená spojení: —    •    Celkem: —", text.czech)

    def test_forward_session_runtime_zero_is_distinct_from_missing(self):
        host, _ = self.render(sync_endpoint(), kind="forward")
        row = host.snapshot.forward[0]
        row.pop("totalConnections")
        row.pop("totalInboundData")
        host.update_endpoint_details()
        text = host.endpoint_session_info
        self.assertIn("Open connections: 0    •    Total connections: —", text.english)
        self.assertIn("Data to destination: 0 B    •    Back: —", text.english)
        self.assertIn("Data k cíli: 0 B    •    Zpět: —", text.czech)

    def test_complete_native_unpaused_sync_omissions_are_zero_not_unknown(self):
        host, _ = self.render(sync_endpoint(), sync_endpoint())
        host.snapshot.sync[0].update(version=1, creationTime="2026-01-01T12:00:00Z",
                                     creatingVersion="0.18.1")
        host.update_endpoint_details()
        self.assertEqual(host.endpoint_session_info.english, "Successful cycles: 0    •    Conflicts: 0")

if __name__ == "__main__":
    unittest.main()
