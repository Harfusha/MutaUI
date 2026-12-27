"""Sync endpoint guidance must not reject an unambiguous local path containing '@'."""

import os

import pytest


@pytest.mark.parametrize(
    ("endpoint", "valid"),
    [
        ("/synthetic/project@2", True),
        ("./project@2", True),
        ("../project@2", True),
        ("folder/project@2", True),
        ("./project@2/subdir", True),
        ("/synthetic/project@2/subdir", True),
        ("folder/project@2/subdir", True),
        ("~/project@2", True),
        (r"folder\project@2", True),
        (r"\\fixture\share@2\project", True),
        (r"C:\fixture\project@2", True),
        ("user@host:/remote/path", True),
        ("hostalias:/remote/path", True),
        ("user@host:2222:relative/path", True),
        ("ordinary-folder", True),
        ("user@host", False),
        ("user@host.example", False),
        ("user@host/path", False),
        (r"user@host\path", False),
        ("ssh://user@host/path", False),
        ("docker://", False),
        ("-option", False),
        ("synthetic\x00path", False),
        ("", False),
    ],
)
def test_sync_endpoint_keeps_explicit_local_paths_and_bare_ssh_guidance(
    endpoint, valid, tmp_path, monkeypatch
):
    """No daemon, SSH connection, filesystem probe, or user profile is used."""
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
    from mutaui.ui.session_dialog import SessionDialog

    app = QApplication.instance() or QApplication([])
    warnings = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *args: warnings.append(args[1:3]) or QMessageBox.StandardButton.No,
    )
    dialog = SessionDialog("sync", settings_file=tmp_path / "synthetic-settings.json")
    try:
        # QLineEdit may normalize NUL on some Qt builds; the direct validator
        # must reject the exact malformed value independently of the widget.
        assert (dialog.endpoint_error(endpoint) is None) is valid
        if "\x00" in endpoint:
            return
        dialog.a.setText(endpoint)
        dialog.b.setText("/synthetic/other")
        dialog.validate()
        assert (dialog.result() == QDialog.DialogCode.Accepted) is valid
        assert len(warnings) == (0 if valid else 1)
        if valid:
            assert dialog.arguments()[-2:] == [endpoint, "/synthetic/other"]
    finally:
        dialog.close()
        dialog.deleteLater()
        app.processEvents()
