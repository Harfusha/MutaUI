"""Synthetic process I/O observations must not manufacture throughput."""

from __future__ import annotations

import os
from types import SimpleNamespace

from mutaui.adapters import mutagen_client
from mutaui.adapters.mutagen_client import ProcessSampler
from mutaui.services.monitoring import HistoryStore, Sample

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_process_io_missing_recovery_reset_and_zero_have_distinct_authority(monkeypatch):
    class Gui:
        def cpu_percent(self, *, interval):
            return 0.0

        def memory_info(self):
            return SimpleNamespace(rss=500)

    class Process:
        def __init__(self, pid, name="mutagen"):
            self.pid = pid
            self.info = {"name": name, "memory_info": SimpleNamespace(rss=100)}
            self.identity = 1.0
            self.read = 100
            self.write = 200
            self.failed = False
            self.io_calls = 0

        def create_time(self):
            return self.identity

        def is_running(self):
            return True

        def cpu_times(self):
            return SimpleNamespace(user=1.0, system=0.0)

        def io_counters(self):
            self.io_calls += 1
            if self.failed:
                raise OSError("synthetic inaccessible counter")
            return SimpleNamespace(read_bytes=self.read, write_bytes=self.write)

    process = Process(10)
    other = Process(20)
    unrelated = Process(30, "python")
    active = [process, unrelated]
    clock = [0.0]
    calls = []
    monkeypatch.setattr(mutagen_client.psutil, "Process", lambda _pid: Gui())
    monkeypatch.setattr(mutagen_client.psutil, "process_iter",
        lambda attrs: calls.append(attrs) or list(active))
    monkeypatch.setattr(mutagen_client.time, "monotonic", lambda: clock[0])
    sampler = ProcessSampler()

    def sample():
        clock[0] += 1.0
        data = sampler.sample_detailed()
        return data["read_rate"], data["write_rate"]

    assert sample() == (None, None)
    process.failed = True
    assert sample() == (None, None)
    process.failed = False
    process.read = 10**12
    process.write = 10**12
    assert sample() == (None, None), "recovery must not interpret lifetime bytes as a delta"
    process.write += 20
    assert sample() == (0.0, 20.0)
    process.read = None
    process.write += 5
    assert sample() == (None, 5.0)
    process.read = 10**12 + 30
    assert sample() == (None, 0.0)
    process.read += 4
    process.write = 1
    assert sample() == (4.0, None)
    process.write += 3
    assert sample() == (0.0, 3.0)
    process.identity = 2.0
    assert sample() == (None, None), "PID reuse is a new observation"
    assert sample() == (0.0, 0.0)
    active.append(other)
    process.read += 2
    assert sample() == (None, None), "unknown contributor must not imply a complete total"
    details = {row["pid"]: row for row in sampler.last_processes}
    assert details[10]["read_rate"] == 2.0
    assert details[20]["read_rate"] is None
    assert sample() == (0.0, 0.0)
    active[:] = [unrelated]
    assert sample() == (0.0, 0.0), "confirmed empty process inventory is zero"
    assert process.io_calls == 12 and other.io_calls == 2 and unrelated.io_calls == 0
    assert calls == [["pid", "name"]] * 13


def test_process_io_null_and_measured_zero_are_distinct_in_sqlite_history():
    store = HistoryStore(":memory:")
    try:
        store.add(Sample(ts=1.0, read_rate=None, write_rate=0.0))
        store.add(Sample(ts=2.0, read_rate=0.0, write_rate=None))
        assert store.db.execute("SELECT read_rate, write_rate FROM metrics ORDER BY ts").fetchall() == [
            (None, 0.0), (0.0, None),
        ]
    finally:
        store.close()


def test_process_io_table_unknown_and_numeric_roles_recover_without_stale_values():
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QTableWidget
    from mutaui.ui.controllers import monitoring_controller as controller

    app = QApplication.instance() or QApplication([])
    table = QTableWidget(0, 6)
    window = SimpleNamespace(process_table=table, fit_table_to_rows=lambda _table: None)
    def row(pid, read):
        return {"pid": pid, "name": "mutagen", "cpu": 1.0, "memory": 100, "read_rate": read, "write_rate": 0.0}

    def current(pid):
        return next(i for i in range(table.rowCount()) if table.item(i, 0).data(Qt.ItemDataRole.UserRole) == pid)

    controller.MonitoringMixin.fill_processes(window, [row(1, 0.0), row(2, 1024.0), row(3, None)])
    assert table.item(current(1), 4).text() == "0 B/s"
    assert table.item(current(3), 4).text() == "—"
    assert controller._format_process_io_rate(None) == "—"
    assert controller._format_process_io_rate(0.0) == "0 B/s"

    controller.MonitoringMixin.fill_processes(window, [row(1, 0.0), row(2, None), row(3, 1024.0)])
    assert table.item(current(2), 4).text() == "—"
    assert table.item(current(3), 4).text() == "1.0 KB/s"
    if hasattr(controller, "_ProcessNumberItem"):
        assert table.item(current(2), 4).data(Qt.ItemDataRole.UserRole) is None
        assert table.item(current(3), 4).data(Qt.ItemDataRole.UserRole) == 1024.0
        table.sortItems(4, Qt.SortOrder.AscendingOrder)
        assert [table.item(i, 0).data(Qt.ItemDataRole.UserRole) for i in range(3)] == [1, 3, 2]
    table.close()
    assert app is not None
