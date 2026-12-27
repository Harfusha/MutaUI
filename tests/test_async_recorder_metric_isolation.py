"""Isolate binding-invalid metric integers without dropping valid queued history."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from mutaui.services.async_recorder import AsyncRecorder
from mutaui.services.monitoring import HistoryStore, Sample


class AsyncRecorderMetricIsolationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "synthetic.db"
        self.now = time.time()

    def initialize(self):
        store = HistoryStore(self.path)
        store.add_event("stored before batch", now=self.now)
        return store

    def recorder(self):
        return AsyncRecorder(self.path, batch_size=32, flush_seconds=0.01)

    def test_bad_metrics_do_not_erase_valid_events_or_ordered_clear(self):
        self.initialize().close()
        recorder = self.recorder()
        with recorder._condition:
            self.assertTrue(recorder.add(Sample(ts=self.now+1, processes=2)))
            self.assertTrue(recorder.add_event("before clear", now=self.now+1))
            self.assertTrue(recorder.add(Sample(ts=self.now+2, memory=2**80)))
            self.assertTrue(recorder.add_remote("synthetic host", self.now+2, {"agent_count": -(2**80)}))
            self.assertIsNone(recorder.clear_events())
            self.assertTrue(recorder.add_event("after clear", now=self.now+3))
            self.assertTrue(recorder.add_remote("synthetic host", self.now+3, {"agent_count": 3}))
            recorder.request_close()
        self.assertTrue(recorder.close())
        self.assertEqual((recorder.failed, recorder.failed_metrics, recorder.failed_events), (2,2,0))
        self.assertIs(recorder.take_completed_clear_result(), True)
        self.assertIsNone(recorder.take_completed_clear_result())
        store = HistoryStore(self.path)
        try:
            self.assertEqual(store.db.execute("SELECT processes FROM metrics").fetchall(), [(2,)])
            self.assertEqual(store.db.execute("SELECT agent_count FROM remote_metrics").fetchall(), [(3,)])
            self.assertEqual([msg for _,_,msg in store.events()], ["after clear"])
        finally:
            store.close()

    def test_genuine_database_failure_still_rolls_back_original_batch_once(self):
        store = self.initialize()
        store.db.execute(
            "CREATE TRIGGER reject_event_insert BEFORE INSERT ON events "
            "WHEN NEW.message = 'reject' BEGIN SELECT RAISE(ABORT, 'write refused'); END"
        )
        store.db.commit()
        store.close()
        recorder = self.recorder()
        with recorder._condition:
            self.assertTrue(recorder.add(Sample(ts=self.now+1, processes=2)))
            self.assertTrue(recorder.add(Sample(ts=self.now+2, memory=2**80)))
            self.assertTrue(recorder.add_event("reject", now=self.now+2))
            self.assertIsNone(recorder.clear_events())
            recorder.request_close()
        self.assertTrue(recorder.close())
        self.assertEqual((recorder.failed, recorder.failed_metrics, recorder.failed_events), (4,2,1))
        self.assertIn("write refused", recorder.last_error)
        self.assertIs(recorder.take_completed_clear_result(), False)
        self.assertIsNone(recorder.take_completed_clear_result())
        store = HistoryStore(self.path)
        try:
            self.assertEqual(store.db.execute("SELECT COUNT(*) FROM metrics").fetchone()[0], 0)
            self.assertEqual([msg for _,_,msg in store.events()], ["stored before batch"])
        finally:
            store.close()

    def test_ordinary_signed_integer_limits_nullable_and_float_values_unchanged(self):
        self.initialize().close()
        recorder = self.recorder()
        with recorder._condition:
            self.assertTrue(recorder.add(Sample(
                ts=self.now+1, processes=-(1<<63), active_sessions=(1<<63)-1,
                read_rate=1.5, write_rate=None,
            )))
            self.assertTrue(recorder.add_remote("synthetic host", self.now+1, {"agent_count": (1<<63)-1, "cpu": 2.5}))
            self.assertTrue(recorder.add_event("valid", now=self.now+1))
            recorder.request_close()
        self.assertTrue(recorder.close())
        self.assertEqual((recorder.failed, recorder.failed_metrics, recorder.failed_events), (0,0,0))
        store = HistoryStore(self.path)
        try:
            self.assertEqual(
                store.db.execute("SELECT processes, active_sessions, read_rate, write_rate FROM metrics").fetchall(),
                [(-(1<<63), (1<<63)-1, 1.5, None)],
            )
            self.assertEqual(store.db.execute("SELECT agent_count,cpu FROM remote_metrics").fetchall(), [((1<<63)-1,2.5)])
            self.assertEqual([msg for _,_,msg in store.events()], ["stored before batch","valid"])
        finally:
            store.close()

    def test_only_bad_measurement_is_counted_and_later_write_recovers(self):
        self.initialize().close()
        recorder = self.recorder()
        try:
            self.assertTrue(recorder.add(Sample(ts=self.now+1, memory=2**80)))
            self.assertTrue(recorder.wait_idle(timeout=2))
            self.assertEqual((recorder.failed, recorder.failed_metrics), (1,1))
            self.assertTrue(recorder.last_error)
            self.assertFalse(recorder.finished)
            self.assertTrue(recorder.add_event("still recording", now=self.now+2))
            self.assertTrue(recorder.wait_idle(timeout=2))
            self.assertEqual((recorder.failed, recorder.failed_metrics), (1,1))
            self.assertEqual(recorder.last_error, "")
        finally:
            self.assertTrue(recorder.close())


if __name__ == "__main__":
    unittest.main()
