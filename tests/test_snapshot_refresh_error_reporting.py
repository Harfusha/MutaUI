from types import SimpleNamespace
from unittest.mock import Mock

from mutaui.ui.controllers import snapshot_controller


def test_snapshot_refresh_error_is_visible_in_bilingual_footer_without_a_modal_dialog(
    monkeypatch,
):
    set_localized_text = Mock()
    monkeypatch.setattr(snapshot_controller, "set_localized_text", set_localized_text)
    footer = Mock()
    host = SimpleNamespace(
        add_log=Mock(),
        report_error=Mock(),
        footer=footer,
    )

    snapshot_controller.SnapshotLifecycleMixin.report_refresh_error(
        host, "Mutagen daemon is unavailable"
    )

    host.add_log.assert_called_once_with("ERROR: Mutagen daemon is unavailable")
    set_localized_text.assert_called_once_with(
        footer,
        "Session refresh failed",
        czech="Obnovení relací selhalo",
    )
    host.report_error.assert_not_called()
