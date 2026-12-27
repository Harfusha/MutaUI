"""Portable profile review shows endpoints without disclosing embedded credentials."""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from mutaui.services.connection_profiles import ConnectionProfile
from mutaui.services.portable_bundle import BundleLoad
from mutaui.ui import portable_import_preview as preview_module
from mutaui.ui.portable_import_preview import (
    PortableImportPreviewDialog,
    _preview_item,
    _profile_endpoint_review_item,
)


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def _profiles():
    incoming = ConnectionProfile(
        "profile-fixture",
        "Incoming profile",
        "sync",
        "[redacted-local-path]",
        "incoming-host:/path/<literal>&tail",
    )
    existing = ConnectionProfile(
        incoming.id,
        "Existing profile",
        "sync",
        "ssh://example-user:PRIVATE_PASSWORD_MARKER@old-host/path",
        "old-host:/old/<literal>&tail",
    )
    return incoming, existing


def _record(profile):
    return {
        "id": profile.id,
        "name": profile.name,
        "kind": profile.kind,
        "endpoint_a": profile.endpoint_a,
        "endpoint_b": profile.endpoint_b,
        "tags": list(profile.tags),
        "favorite": profile.favorite,
        "defaults": dict(profile.defaults),
        "created_at": profile.created_at,
        "updated_at": profile.updated_at,
    }


def _bundle(incoming):
    return BundleLoad(
        {
            "items": {
                "connection_profiles": [_record(incoming)],
                "ignore_presets": [],
                "project_references": [],
                "preferences": {},
            }
        },
        True,
    )


def test_conflict_review_shows_incoming_and_existing_endpoints(qapp, monkeypatch):
    monkeypatch.setattr(preview_module, "active_language", lambda: "en")
    incoming, existing = _profiles()
    dialog = PortableImportPreviewDialog(None, _bundle(incoming), [existing])
    try:
        table = dialog.table
        assert table.columnCount() == 6
        review = table.item(0, 4)
        visible = review.text()
        tooltip = review.toolTip()
        assert "Incoming A: [redacted-local-path]" in visible
        assert "Incoming B:" in visible and "Existing A:" in visible and "Existing B:" in visible
        assert "ssh://example-user@old-host/path" in tooltip
        assert "incoming-host:/path/&lt;literal&gt;&amp;tail" in tooltip
        assert "old-host:/old/&lt;literal&gt;&amp;tail" in tooltip
        assert "PRIVATE_PASSWORD_MARKER" not in visible + tooltip
        assert "credential omitted" in tooltip
        assert dialog.profile_choices() == {incoming.id: "skip"}
        action = table.cellWidget(0, 3)
        action.setCurrentIndex(action.findData("merge"))
        assert dialog.profile_choices() == {incoming.id: "merge"}
    finally:
        dialog.close()


def test_new_profile_review_has_bounded_text_and_full_literal_tooltip(qapp):
    incoming = ConnectionProfile(
        "new-fixture", "New profile", "sync",
        "./" + "a" * 140, "other-host:/<folder>&literal",
    )
    item = _profile_endpoint_review_item(incoming, None, "en")
    assert len(item.text()) < 2 * 80
    assert "…" in item.text()
    assert incoming.endpoint_a in item.toolTip()
    assert "other-host:/&lt;folder&gt;&amp;literal" in item.toolTip()
    assert "Existing" not in item.text() + item.toolTip()


def test_review_tooltips_preserve_literal_paths_and_localized_masking(qapp):
    incoming, existing = _profiles()
    item = _profile_endpoint_review_item(incoming, existing, "cs")
    assert "Nové A:" in item.text() and "Stávající A:" in item.text()
    assert "přihlašovací údaj skryt" in item.toolTip()
    assert "PRIVATE_PASSWORD_MARKER" not in item.text() + item.toolTip()
    masked_incoming = ConnectionProfile(
        "masked-fixture", "Masked profile", "sync",
        "ssh://example-user:PRIVATE_PASSWORD_MARKER@incoming-host/path",
        "[redacted-local-path]",
    )
    masked = _profile_endpoint_review_item(masked_incoming, None, "en")
    assert "PRIVATE_PASSWORD_MARKER" not in masked.text() + masked.toolTip()
    assert "credential omitted" in masked.toolTip()
    assert "[redacted-local-path]" in masked.text()
    literal = _preview_item("path/<literal>&text\nsecond")
    assert literal.text() == "path/<literal>&text\nsecond"
    assert "path/&lt;literal&gt;&amp;text<br>second" in literal.toolTip()
    assert _preview_item("").toolTip() == ""
