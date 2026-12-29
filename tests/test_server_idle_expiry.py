"""Server scope must expire even when no new snapshot arrives."""

import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import app
from mutaui.adapters.mutagen_client import Snapshot
from mutaui.services.session_doctor import FRESHNESS_SECONDS
from mutaui.ui.controllers import servers_endpoints_controller as controller
from mutaui.ui.preferences import active_language, set_active_language


def test_unknown_server_counts_localize_unverified_rows():
    for count, en, cs in (
        (1, "1 unverified row", "1 neověřený řádek"),
        (2, "2 unverified rows", "2 neověřené řádky"),
        (5, "5 unverified rows", "5 neověřených řádků"),
    ):
        assert controller._server_count_pair("sync", count, "unknown") == (
            f"Sync: count unavailable ({en})",
            f"Synchronizace: počet nedostupný ({cs})",
        )


def test_server_scope_expires_each_kind_without_refresh(tmp_path, monkeypatch):
    monkeypatch.setenv("MUTAGEN_CONTROL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("MUTAGEN_DATA_DIRECTORY", str(tmp_path / "data"))
    qt = QApplication.instance() or QApplication([])
    language = active_language()
    window = app.MainWindow(demo=True)
    client = window.client
    try:
        window.timer.stop()
        window.metric_timer.stop()
        window.tail_timer.stop()
        window.apply_ui_language("en")
        window.set_page(10)
        window.demo = False
        window.client = SimpleNamespace(binary="synthetic-cli")
        now = datetime.now(UTC)
        monkeypatch.setattr(controller, "datetime", SimpleNamespace(now=lambda zone: now))
        window.snapshot = Snapshot(
            binary="synthetic-cli", daemon=True, sync_status="fresh", forward_status="fresh",
            sync_observed_at=now - timedelta(seconds=FRESHNESS_SECONDS),
            forward_observed_at=now,
            sync=[{
                "identifier": "synthetic-id", "status": "watching",
                "alpha": {"protocol": 0, "path": "/local"},
                "beta": {"protocol": 1, "host": "alpha.invalid", "path": "/remote"},
            }],
        )
        window.update_server_groups()
        timer = window._server_expiry_timer
        assert timer.isActive() and timer.interval() == 1
        assert window.b_srv_sync.isEnabled()

        now += timedelta(seconds=1)
        timer.timeout.emit()
        assert not window.b_srv_sync.isEnabled()
        assert "1 sync session (last known)" in window.server_scope_label.text()
        assert "0 port forwards (last known)" not in window.server_scope_label.text()
        assert timer.isActive() and timer.interval() == (FRESHNESS_SECONDS - 1) * 1000 + 1

        now += timedelta(seconds=FRESHNESS_SECONDS)
        timer.timeout.emit()
        assert "0 port forwards (last known)" in window.server_scope_label.text()
        assert not timer.isActive()
    finally:
        window.demo = True
        window.client = client
        window._allow_exit = True
        window.close()
        window.history.close()
        set_active_language(language)
        qt.processEvents()
