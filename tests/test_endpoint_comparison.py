from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from mutaui.adapters.mutagen_client import Snapshot
from mutaui.ui.controllers.servers_endpoints_controller import ServersEndpointsMixin


def test_endpoint_search_selects_exact_id_by_address_and_keeps_draft_on_refresh():
    app = QApplication.instance() or QApplication([])
    window = ServersEndpointsMixin()
    window.ui_language = "en"
    window.pages = SimpleNamespace(currentIndex=lambda: 9)
    window.refresh = lambda **_kwargs: None
    candidates = [
        {
            "identifier": "sync-same-first",
            "name": "Duplicate",
            "alpha": {"path": "C:/mirror"},
            "status": 6,
        },
        {
            "identifier": "sync-same-second",
            "name": "Duplicate",
            "alpha": {"path": "C:/second-tree"},
            "beta": {"protocol": 1, "host": "build.example.test", "path": "/srv/build"},
            "status": 6,
        },
    ]
    window.snapshot = Snapshot(binary="mutagen", sync=candidates)
    page = window.endpoints_page()
    window.update_endpoint_sessions(window.snapshot)
    page.show()
    app.processEvents()
    try:
        combo = window.endpoint_combo
        editor = combo.lineEdit()
        editor.setFocus()
        editor.selectAll()
        QTest.keyClicks(editor, "BUILD.EXAMPLE.TEST")
        app.processEvents()
        completer = combo.completer()
        assert completer.completionCount() == 1
        completion = completer.completionModel().index(0, 0)
        assert completion.data(Qt.ItemDataRole.UserRole) == ("sync", "sync-same-second")
        completer.popup().setCurrentIndex(completion)
        QTest.keyClick(completer.popup(), Qt.Key.Key_Return)
        app.processEvents()
        assert combo.currentData() == ("sync", "sync-same-second")
        assert "second-tree" in window.endpoint_cards["left"]["address"].text()

        combo.setEditText("second-tree")
        candidates[1]["paused"] = True
        window.update_endpoint_sessions(window.snapshot)
        assert combo.currentData() == ("sync", "sync-same-second")
        assert combo.currentText() == "second-tree"
    finally:
        page.close()
