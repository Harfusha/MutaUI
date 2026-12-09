"""Notification chooser preserves exact session identity while showing names."""

from types import SimpleNamespace
from typing import Any

from mutaui.ui.controllers import tray_controller


def test_notification_chooser_displays_session_names(monkeypatch: Any) -> None:
    launched: list[dict[str, str]] = []
    window = SimpleNamespace(
        _last_notification_session_keys=(("sync", "s1"), ("forward", "f1"), ("sync", "missing")),
        snapshot=SimpleNamespace(
            sync=[{"identifier": "s1", "name": "Photos"}],
            forward=[{"identifier": "f1", "name": "Photos"}],
        ),
        handle_launch_request=launched.append,
    )
    monkeypatch.setattr(tray_controller, "active_language", lambda: "en")

    def choose(*args: Any) -> tuple[str, bool]:
        labels = args[3]
        assert labels == ["Sync: Photos (s1)", "Forward: Photos (f1)", "sync: missing"]
        return labels[1], True

    monkeypatch.setattr(tray_controller.QInputDialog, "getItem", choose)
    tray_controller.TrayMixin.open_notified_issue(window)
    assert launched == [{"command": "open_session", "session_id": "f1"}]
