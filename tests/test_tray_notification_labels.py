"""Notification chooser preserves exact session identity while showing names."""

from types import SimpleNamespace
from typing import Any

from mutaui.ui.controllers import tray_controller


def test_notification_chooser_displays_session_names(monkeypatch: Any) -> None:
    launched: list[dict[str, object]] = []
    client = SimpleNamespace(binary="synthetic-cli")
    scope = (client, client.binary)
    window = SimpleNamespace(
        client=client, _last_notification_scope=scope,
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
    assert launched == [{
        "command": "open_notification_session", "session_kind": "forward", "session_id": "f1",
        "notification_scope": scope,
    }]


def test_notification_chooser_does_not_route_after_client_switch_aba(monkeypatch: Any) -> None:
    launched = []
    shown = []
    notices = []
    client = SimpleNamespace(binary="synthetic-cli")
    window = SimpleNamespace(
        client=client, _last_notification_scope=(client, client.binary),
        _last_notification_session_keys=(("sync", "s1"), ("forward", "f1")),
        snapshot=SimpleNamespace(sync=[], forward=[]),
        handle_launch_request=launched.append, show_window=lambda: shown.append(True),
    )
    monkeypatch.setattr(tray_controller, "active_language", lambda: "en")
    monkeypatch.setattr(
        tray_controller.QMessageBox, "information", lambda *args: notices.append(args[1:]),
    )

    def choose(*args: Any) -> tuple[str, bool]:
        window.client = SimpleNamespace(binary="different-cli")
        window.client = SimpleNamespace(binary=client.binary)
        return args[3][0], True

    monkeypatch.setattr(tray_controller.QInputDialog, "getItem", choose)
    tray_controller.TrayMixin.open_notified_issue(window)
    assert launched == []
    assert shown == [True]
    assert len(notices) == 1
