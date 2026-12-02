"""Restart inventories and metadata completion never infer or overwrite exact-ID evidence."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from mutaui.adapters.settings import DEFAULT_SETTINGS
from mutaui.services import replacement, replacement_journal
from mutaui.services.replacement_journal import (
    ReplacementJournal,
    ReplacementJournalError,
    pending_replacements,
    recover_replacement,
)
from tests.test_replacement import _case


def test_empty_inventory_and_unpublished_scratch_file_are_not_recovery_authority(tmp_path):
    root = tmp_path / "journal"
    assert pending_replacements(root) == ()
    root.mkdir()
    scratch = root / ".unpublished.json"
    scratch.write_bytes(b"interrupted atomic write")
    assert pending_replacements(root) == ()
    assert scratch.read_bytes() == b"interrupted atomic write"


def test_inventory_rejects_a_valid_record_renamed_to_another_session_hash(tmp_path):
    request, _ = _case()
    with ReplacementJournal(tmp_path, request.previous_session_identifier) as journal:
        journal.begin(request)
    wrong = tmp_path / ("f" * 64 + ".json")
    journal.path.rename(wrong)
    before = wrong.read_bytes()
    with pytest.raises(ReplacementJournalError, match="filename does not match"):
        pending_replacements(tmp_path)
    assert wrong.read_bytes() == before


def test_inventory_rejects_unexpected_entry_without_hiding_valid_pending_recovery(tmp_path):
    request, _ = _case()
    with ReplacementJournal(tmp_path, request.previous_session_identifier) as journal:
        journal.begin(request)
    before = journal.path.read_bytes()
    (tmp_path / "operator-notes.txt").write_bytes(b"retained")
    with pytest.raises(ReplacementJournalError, match="unexpected entry"):
        pending_replacements(tmp_path)
    assert journal.path.read_bytes() == before


def test_inventory_handles_a_record_removed_before_its_private_read(tmp_path, monkeypatch):
    request, _ = _case()
    with ReplacementJournal(tmp_path, request.previous_session_identifier) as journal:
        journal.begin(request)
    real_read = replacement_journal.read_private_bytes

    def disappearing(path, **kwargs):
        path.unlink()
        return real_read(path, **kwargs)

    monkeypatch.setattr(replacement_journal, "read_private_bytes", disappearing)
    assert pending_replacements(tmp_path) == ()


@pytest.mark.parametrize("operation", ["inventory", "begin"])
def test_linked_root_metadata_never_becomes_recovery_authority(tmp_path, monkeypatch, operation):
    request, _ = _case()
    root = tmp_path / "journal"
    root.mkdir()
    actual = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == root or actual(path))
    with pytest.raises(ReplacementJournalError, match="symbolic link"):
        if operation == "inventory":
            pending_replacements(root)
        else:
            with ReplacementJournal(root, request.previous_session_identifier):
                pytest.fail("linked root entered")
    assert list(root.iterdir()) == []


@pytest.mark.parametrize("identifier", ["", "--all", "name with spaces"])
def test_journal_constructor_rejects_selectors_in_place_of_exact_identifier(tmp_path, identifier):
    with pytest.raises(ReplacementJournalError, match="Invalid exact session identifier"):
        ReplacementJournal(tmp_path, identifier)
    assert list(tmp_path.iterdir()) == []


def test_closed_journal_cannot_advance_or_replace_its_durable_phase(tmp_path):
    request, _ = _case()
    with ReplacementJournal(tmp_path, request.previous_session_identifier) as journal:
        journal.begin(request)
    before = journal.path.read_bytes()
    with pytest.raises(ReplacementJournalError, match="must be locked"):
        journal.advance("terminating")
    assert journal.path.read_bytes() == before
    assert journal.record.phase == "prepared"
    journal.__exit__()  # Idempotent teardown must not release somebody else's lock.


def test_journal_binding_cannot_be_changed_by_a_different_request(tmp_path):
    request, _ = _case()
    with ReplacementJournal(tmp_path, request.previous_session_identifier) as journal:
        with pytest.raises(ReplacementJournalError, match="another exact session"):
            journal.begin(replace(request, previous_session_identifier="sync-other"))
        assert not journal.path.exists() and journal.record is None
        journal.begin(request)
        assert journal.record.session_identifier == request.previous_session_identifier


@pytest.mark.parametrize("prepared", [False, True])
def test_invalid_phase_cannot_begin_or_corrupt_transaction(tmp_path, prepared):
    request, _ = _case()
    with ReplacementJournal(tmp_path, request.previous_session_identifier) as journal:
        if prepared:
            journal.begin(request)
        before = journal.path.read_bytes() if prepared else None
        with pytest.raises(ReplacementJournalError, match="not prepared or phase is invalid"):
            journal.advance("not-a-phase")
        assert (journal.path.read_bytes() if prepared else None) == before


def test_unprepared_metadata_completion_cannot_create_provenance(tmp_path):
    request, _ = _case()
    with (
        ReplacementJournal(tmp_path / "journal", request.previous_session_identifier) as journal,
        pytest.raises(ReplacementJournalError, match="No replacement is prepared"),
    ):
        journal.finalize_metadata("sync-new", request.new_create_arguments)
    assert not (tmp_path / "session-provenance.json").exists()


@pytest.mark.parametrize("mismatch", ["identifier", "arguments", "restore"])
def test_metadata_completion_requires_the_verified_identifier_and_exact_command(tmp_path, mismatch):
    request, _ = _case()
    with ReplacementJournal(tmp_path / "journal", request.previous_session_identifier) as journal:
        journal.begin(request)
        journal.advance("native-verified", new_identifier="sync-new")
        before = journal.path.read_bytes()
        identifier = "sync-other" if mismatch == "identifier" else "sync-new"
        arguments = (
            request.new_create_arguments + ("--unexpected",)
            if mismatch == "arguments"
            else request.new_create_arguments
        )
        with pytest.raises(ReplacementJournalError, match="differs from the verified"):
            journal.finalize_metadata(identifier, arguments, restored=mismatch == "restore")
        assert journal.path.read_bytes() == before
    assert not (tmp_path / "session-provenance.json").exists()


@pytest.mark.parametrize("settings_bytes", [b"invalid JSON", b'{"schema_version":999}'])
def test_invalid_settings_during_metadata_recovery_are_preserved_with_pending_receipt(
    tmp_path, settings_bytes
):
    request, _ = _case()
    settings_file = tmp_path / "settings.json"
    settings_file.write_bytes(settings_bytes)
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
        journal.advance("native-verified", new_identifier="sync-new")
        before = journal.path.read_bytes()
        with pytest.raises(
            ReplacementJournalError, match="settings are invalid|settings need review"
        ):
            journal.finalize_metadata("sync-new", request.new_create_arguments)
        assert journal.path.read_bytes() == before
    assert settings_file.read_bytes() == settings_bytes
    assert pending_replacements(root)[0].phase == "native-verified"


def test_external_settings_edit_wins_over_prepared_metadata_recovery(tmp_path, monkeypatch):
    request, _ = _case()
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                **DEFAULT_SETTINGS,
                "favorites": {"sync": [request.previous_session_identifier], "forward": []},
            }
        ),
        encoding="utf-8",
    )
    external = json.dumps({**DEFAULT_SETTINGS, "theme": "dark"}).encode()
    actual = replacement.migrate_replacement_preferences

    def concurrently_edited(*args, **kwargs):
        result = actual(*args, **kwargs)
        settings_file.write_bytes(external)
        return result

    monkeypatch.setattr(replacement, "migrate_replacement_preferences", concurrently_edited)
    with ReplacementJournal(tmp_path / "journal", request.previous_session_identifier) as journal:
        journal.begin(request)
        journal.advance("native-verified", new_identifier="sync-new")
        before = journal.path.read_bytes()
        with pytest.raises(ReplacementJournalError, match="settings changed during"):
            journal.finalize_metadata("sync-new", request.new_create_arguments)
        assert journal.path.read_bytes() == before
    assert settings_file.read_bytes() == external


def test_recovery_of_missing_or_completed_receipt_never_issues_native_commands(tmp_path):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
        reviewed = journal.record
        journal.advance("aborted")
    for missing in (False, True):
        if missing:
            journal.path.unlink()
        with pytest.raises(ReplacementJournalError, match="No pending replacement"):
            recover_replacement(
                root,
                request.previous_session_identifier,
                backend,
                consent=True,
                reviewed_record=reviewed,
                audit=lambda _: pytest.fail("no action can be audited as prepared"),
            )
        assert backend.commands == []
