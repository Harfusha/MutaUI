"""Copy the displayed endpoint address, never the Python representation of a native row."""

import os
from types import SimpleNamespace
from unittest.mock import patch

import pytest


def exercise_copy(controller, kind, session, expected):
    copied = []
    feedback = []
    clipboard = SimpleNamespace(setText=copied.append)
    status = SimpleNamespace(showMessage=lambda text, duration: feedback.append((text, duration)))
    window = SimpleNamespace(
        selected_session=lambda requested: session if requested == kind else None,
        statusBar=lambda: status,
    )
    with patch.object(controller, "QApplication", SimpleNamespace(clipboard=lambda: clipboard)), \
         patch.object(controller, "active_language", lambda: "en"), \
         patch.object(controller, "translate_text", lambda text, language: text):
        controller.SessionActionsMixin.copy_session_paths(window, kind)
    assert copied == ([expected] if expected else [])
    assert feedback == ([("Copied endpoint paths to clipboard", 3000)] if expected else [])


@pytest.mark.parametrize(
    ("kind", "session", "expected"),
    [
        ("sync", {"alpha": {"path": "/local"}, "beta": {"path": "/other"}}, "/local <-> /other"),
        ("sync", {
            "alpha": {"protocol": 1, "user": "fixture-user", "host": "fixture-host", "port": 2222, "path": "/repo"},
            "beta": {"path": "/local"},
        }, "fixture-user@fixture-host:2222:/repo <-> /local"),
        ("sync", {
            "alpha": {"protocol": "ssh", "host": "fixture-host", "path": "relative/repo"},
            "beta": {"protocol": 11, "host": "container", "path": "/work"},
        }, "fixture-host:relative/repo <-> docker://container/work"),
        ("forward", {
            "source": {"endpoint": "tcp:localhost:8080"},
            "destination": {"endpoint": "unix:/synthetic/socket"},
        }, "tcp:localhost:8080 -> unix:/synthetic/socket"),
        ("forward", {
            "source": {"protocol": "ssh", "host": "fixture-host", "user": "fixture-user", "port": 2222, "endpoint": "unix:/service.sock"},
            "destination": {"protocol": "docker", "host": "fixture-container", "endpoint": "tcp:localhost:99"},
        }, "fixture-user@fixture-host:2222:unix:/service.sock -> docker://fixture-container:tcp:localhost:99"),
        ("forward", {
            "source": "tcp:localhost:8080", "destination": "fixture-host:tcp:localhost:99",
        }, "tcp:localhost:8080 -> fixture-host:tcp:localhost:99"),
        ("sync", {"alpha": {"raw": "legacy@fixture:/path"}, "beta": {"path": "/local"}}, "legacy@fixture:/path <-> /local"),
        ("sync", {"alpha": "fixture-host:/repo", "beta": "/local"}, "fixture-host:/repo <-> /local"),
        ("sync", {"alpha": None, "beta": {"path": "/only"}}, "/only"),
        ("forward", {"source": None, "destination": {"endpoint": "tcp:localhost:99"}}, "tcp:localhost:99"),
        ("forward", {"source": {"endpoint": "tcp:localhost:99"}, "destination": {}}, "tcp:localhost:99"),
        ("forward", {"source": {"protocol": 1, "endpoint": "tcp:localhost:99"}, "destination": {}}, ""),
        ("forward", {"source": {"protocol": 1, "host": "fixture-host", "port": True, "endpoint": "tcp:localhost:99"}}, ""),
        ("forward", {"source": {"protocol": 999, "endpoint": "tcp:localhost:99", "raw": "known raw fixture"}}, "known raw fixture"),
        ("sync", {"alpha": {"path": 123}, "beta": None}, ""),
        ("sync", {"alpha": {"protocol": 1, "path": "/repo", "raw": "fixture-host:/repo"}, "beta": {}}, "fixture-host:/repo"),
        ("forward", {"source": {}, "destination": None}, ""),
        ("forward", None, ""),
        ("sync", {"alpha": {"path": "—"}, "beta": ""}, "—"),
    ],
)
def test_copy_endpoint_paths_matches_native_display(kind, session, expected):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from mutaui.ui.controllers import session_actions_controller

    exercise_copy(session_actions_controller, kind, session, expected)
