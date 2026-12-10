from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from mutaui.services.packaged_project_acceptance import (
    _cleanup_temp_if_idle,
    _wait_for_preview_workers,
    run_project_hook_acceptance,
)
from mutaui.ui.preferences import active_language, set_active_language


@pytest.mark.parametrize("language", ["en", "cs"])
def test_project_hook_acceptance_self_test_uses_no_real_cli(language):
    previous_language = active_language()
    set_active_language(language)
    try:
        run_project_hook_acceptance()
    finally:
        set_active_language(previous_language)


def test_self_test_timeout_preserves_temp_dir_until_its_worker_finishes(tmp_path):
    app = QApplication.instance() or QApplication([])
    dialog = SimpleNamespace(
        _running=False,
        _active_worker=None,
        _preview_pending=True,
        _preview_workers={},
    )
    temporary = tmp_path / "retained-project"
    temporary.mkdir()
    (temporary / "mutagen.yml").write_text("sync: {}\n", encoding="utf-8")

    with pytest.raises(TimeoutError, match="preview workers"):
        _wait_for_preview_workers(app, dialog, timeout_seconds=0.01)

    assert not _cleanup_temp_if_idle(temporary, [dialog])
    assert (temporary / "mutagen.yml").exists()
    dialog._preview_pending = False
    assert _cleanup_temp_if_idle(temporary, [dialog])
    assert not temporary.exists()
