"""Forward listener scope must describe the actual transport, not path punctuation."""

import os

import pytest

from mutaui.services.forward_configuration import classify_forward_listener


@pytest.mark.parametrize(
    ("endpoint", "scope", "warning"),
    [
        ("hostalias:unix:/run/service.sock", "remote", True),
        ("hostalias:24:unix:relative.sock", "remote", True),
        ("hostalias:unix:~/service@team.sock", "remote", True),
        ("hostalias:npipe:service", "remote", True),
        ("hostalias:24:npipe:service", "remote", True),
        ("hostalias:tcp:localhost:8080", "remote", True),
        ("hostalias:24:tcp6:localhost:8080", "remote", True),
        ("operator@host:unix:/run/service.sock", "remote", True),
        ("docker://fixture:unix:/run/service.sock", "remote", True),
        ("unix:/tmp/service@team.sock", "unix", False),
        ("unix:relative:unix:service@team.sock", "unix", False),
        ("npipe:service@team", "named_pipe", False),
        ("unix:/tmp/service.sock", "unix", False),
        ("npipe:service", "named_pipe", False),
        ("tcp:localhost:8080", "loopback", False),
        ("tcp4:127.0.0.1:8080", "loopback", False),
        ("tcp6:[::1]:8080", "loopback", False),
        ("tcp:0.0.0.0:8080", "wildcard", True),
        ("tcp:192.0.2.1:8080", "specific_interface", True),
        ("unrecognized", "other", True),
    ],
)
def test_forward_listener_uses_transport_before_classifying_address(endpoint, scope, warning):
    result = classify_forward_listener(endpoint)
    assert result.scope == scope
    assert result.warning_required is warning
    assert result.is_loopback is (not warning)


@pytest.mark.parametrize(
    ("endpoint", "confirm", "warning_count", "accepted"),
    [
        ("hostalias:unix:/run/service.sock", False, 1, False),
        ("hostalias:24:unix:relative.sock", True, 1, True),
        ("unix:/tmp/service@team.sock", False, 0, True),
        ("tcp:localhost:8080", False, 0, True),
        ("tcp:0.0.0.0:8080", False, 1, False),
    ],
)
def test_new_forward_dialog_reviews_remote_scope_but_not_local_ipc(
    endpoint, confirm, warning_count, accepted, tmp_path, monkeypatch
):
    """No daemon, SSH connection, socket creation, or user profile is used."""
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
    from mutaui.ui.session_dialog import SessionDialog

    app = QApplication.instance() or QApplication([])
    warnings = []
    response = QMessageBox.StandardButton.Yes if confirm else QMessageBox.StandardButton.No
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *args: warnings.append(args[1:3]) or response
    )
    monkeypatch.setattr(SessionDialog, "local_unix_socket_supported", staticmethod(lambda: True))
    dialog = SessionDialog("forward", settings_file=tmp_path / "synthetic-settings.json")
    try:
        dialog.a.setText(endpoint)
        dialog.b.setText("tcp:localhost:9000")
        dialog.validate()
        assert len(warnings) == warning_count
        assert (dialog.result() == QDialog.DialogCode.Accepted) is accepted
        assert dialog.a.text() == endpoint
        assert dialog.b.text() == "tcp:localhost:9000"
    finally:
        dialog.close()
        dialog.deleteLater()
        app.processEvents()
