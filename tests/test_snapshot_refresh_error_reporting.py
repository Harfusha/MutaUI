from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mutaui.ui.controllers import snapshot_controller


@pytest.mark.parametrize(
    ("language", "expected_status"),
    [("en", "Session refresh failed"), ("cs", "Obnovení relací selhalo")],
)
def test_snapshot_refresh_error_is_reported_without_a_modal_dialog(
    monkeypatch, language, expected_status
):
    monkeypatch.setattr(snapshot_controller, "active_language", lambda: language)
    status_bar = Mock()
    host = SimpleNamespace(
        add_log=Mock(),
        report_error=Mock(),
        statusBar=Mock(return_value=status_bar),
    )

    snapshot_controller.SnapshotLifecycleMixin.report_refresh_error(
        host, "Mutagen daemon is unavailable"
    )

    host.add_log.assert_called_once_with("ERROR: Mutagen daemon is unavailable")
    status_bar.showMessage.assert_called_once_with(expected_status, 8000)
    host.report_error.assert_not_called()
