import json
import os
from dataclasses import replace

import pytest

from mutaui.services.replacement import replace_non_project_session
from mutaui.services.replacement_journal import (
    MAX_RECORD_BYTES,
    ReplacementJournal,
    ReplacementJournalError,
    pending_replacements,
    recover_replacement,
)
from tests.test_replacement import _case


def test_journal_exists_before_first_destructive_command(tmp_path):
    request, backend = _case()
    root = tmp_path / "journal"
    terminate = backend.terminate_exact

    def checked_terminate(identifier):
        (record,) = pending_replacements(root)
        assert record.phase == "terminating"
        assert record.old_create_arguments == request.old_create_arguments
        assert record.session_identifier == identifier
        terminate(identifier)

    backend.terminate_exact = checked_terminate
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        receipt = replace_non_project_session(
            request, backend, consent=True, audit=lambda _: None, journal=journal
        )
    assert receipt.verified
    assert pending_replacements(root) == ()
    if os.name != "nt":
        assert not (next(root.glob("*.json")).stat().st_mode & 0o077)


def test_restart_after_terminate_restores_from_durable_validated_command(tmp_path):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
        journal.advance("terminating")
        backend.terminate_exact(request.previous_session_identifier)
        # Simulated process death before the next journal phase.
    assert len(pending_replacements(root)) == 1
    receipt = recover_replacement(
        root,
        request.previous_session_identifier,
        backend,
        consent=True,
        reviewed_record=pending_replacements(root)[0],
        audit=lambda _: None,
    )
    assert receipt.restored_session_identifier == "sync-restored-789"
    assert not receipt.recovery_uncertain
    assert pending_replacements(root) == ()


def test_restart_after_create_without_returned_id_never_guesses_or_duplicates(tmp_path):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
        journal.advance("terminating")
        backend.terminate_exact(request.previous_session_identifier)
        journal.advance("creating")
        backend.create(request.new_create_arguments)
    before = list(backend.commands)
    receipt = recover_replacement(
        root,
        request.previous_session_identifier,
        backend,
        consent=True,
        reviewed_record=pending_replacements(root)[0],
        audit=lambda _: None,
    )
    assert receipt.recovery_uncertain
    assert backend.commands == before
    assert len(pending_replacements(root)) == 1


def test_restart_known_replacement_verifies_and_resumes_exact_id(tmp_path):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
        journal.advance("terminating")
        backend.terminate_exact(request.previous_session_identifier)
        journal.advance("creating")
        new_id = backend.create(request.new_create_arguments)
        journal.advance("created", new_identifier=new_id)
    receipt = recover_replacement(
        root,
        request.previous_session_identifier,
        backend,
        consent=True,
        reviewed_record=pending_replacements(root)[0],
        audit=lambda _: None,
    )
    assert receipt.verified
    assert receipt.new_session_identifier == new_id
    assert backend.commands[-1] == ("resume", new_id)
    assert pending_replacements(root) == ()


def test_pending_journal_blocks_new_replacement_before_terminate(tmp_path):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
    with (
        ReplacementJournal(root, request.previous_session_identifier) as journal,
        pytest.raises(ReplacementJournalError, match="interrupted"),
    ):
        replace_non_project_session(
            request, backend, consent=True, audit=lambda _: None, journal=journal
        )
    assert backend.commands == []


def test_journal_completion_failure_keeps_verified_replacement(tmp_path, monkeypatch):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        advance = journal.advance

        def fail_complete(phase, **kwargs):
            if phase == "completed":
                raise OSError("disk full")
            advance(phase, **kwargs)

        monkeypatch.setattr(journal, "advance", fail_complete)
        receipt = replace_non_project_session(
            request, backend, consent=True, audit=lambda _: None, journal=journal
        )
    assert receipt.verified
    assert receipt.recovery_uncertain
    assert backend.sessions == {"sync-new-456"}
    assert "disk full" in receipt.error


def test_journal_needs_consent_and_rejects_modified_record(tmp_path):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
        raw = json.loads(journal.path.read_text())
        raw["record"]["kind"] = "other"
        journal.path.write_text(json.dumps(raw))
        with pytest.raises(ReplacementJournalError, match="changed outside"):
            journal.advance("terminating")
    with pytest.raises(ReplacementJournalError, match="invalid"):
        pending_replacements(root)
    with pytest.raises(ValueError, match="consent"):
        recover_replacement(
            root,
            request.previous_session_identifier,
            backend,
            consent=False,
            reviewed_record=journal.record,
            audit=lambda _: None,
        )
    assert backend.commands == []


def test_oversized_record_rejected_before_terminate(tmp_path):
    request, backend = _case()
    request = replace(request, new_configuration={"huge": "x" * MAX_RECORD_BYTES})
    with (
        ReplacementJournal(tmp_path / "journal", request.previous_session_identifier) as journal,
        pytest.raises(ReplacementJournalError, match="size limit"),
    ):
        replace_non_project_session(
            request, backend, consent=True, audit=lambda _: None, journal=journal
        )
    assert backend.commands == []


def test_recovery_rejects_journal_changed_after_user_review(tmp_path):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
        reviewed = journal.record
        journal.advance("terminating")
    with pytest.raises(ReplacementJournalError, match="changed after review"):
        recover_replacement(
            root,
            request.previous_session_identifier,
            backend,
            consent=True,
            reviewed_record=reviewed,
            audit=lambda _: None,
        )
    assert backend.commands == []


def test_termination_timeout_with_original_still_present_remains_pending(tmp_path):
    from mutaui.adapters.mutagen_client import MutagenCommandTimeout

    request, backend = _case()
    root = tmp_path / "journal"

    def timeout(_identifier):
        raise MutagenCommandTimeout("RPC may still be completing")

    backend.terminate_exact = timeout
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        receipt = replace_non_project_session(
            request, backend, consent=True, audit=lambda _: None, journal=journal
        )
    assert receipt.recovery_uncertain
    assert not receipt.restore_attempted
    (reviewed,) = pending_replacements(root)
    assert reviewed.outcome_uncertain
    receipt = recover_replacement(
        root,
        request.previous_session_identifier,
        backend,
        consent=True,
        reviewed_record=reviewed,
        audit=lambda _: None,
    )
    assert receipt.recovery_uncertain
    assert len(pending_replacements(root)) == 1
    assert backend.commands == []


@pytest.mark.parametrize(
    "phase", ["terminated", "creating", "created", "restoring", "restore-created"]
)
def test_journal_phase_failure_keeps_known_ids_and_never_blindly_replays(
    tmp_path, monkeypatch, phase
):
    request, backend = _case()
    backend.fail_new_verify = phase in {"restoring", "restore-created"}
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        advance = journal.advance
        failed = False

        def fail_once(current, **kwargs):
            nonlocal failed
            if current == phase and not failed:
                failed = True
                raise OSError("injected journal failure")
            advance(current, **kwargs)

        monkeypatch.setattr(journal, "advance", fail_once)
        receipt = replace_non_project_session(
            request, backend, consent=True, audit=lambda _: None, journal=journal
        )
    assert failed
    assert not receipt.verified
    assert len(backend.sessions) <= 1
    if phase == "restore-created":
        assert receipt.restored_session_identifier == "sync-restored-789"
        assert pending_replacements(root)[0].restored_identifier == "sync-restored-789"
        reviewed = pending_replacements(root)[0]
        recovered = recover_replacement(
            root,
            request.previous_session_identifier,
            backend,
            consent=True,
            reviewed_record=reviewed,
            audit=lambda _: None,
        )
        assert recovered.restored_session_identifier == "sync-restored-789"
        assert not recovered.recovery_uncertain
        assert sum(command[:1] == ("create",) for command in backend.commands) == 2


def test_restart_does_not_resume_a_known_replacement_with_wrong_configuration(tmp_path):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
        backend.terminate_exact(request.previous_session_identifier)
        journal.advance("creating")
        new_id = backend.create(request.new_create_arguments)
        journal.advance("created", new_identifier=new_id)
    backend.fail_new_verify = True
    before = list(backend.commands)
    receipt = recover_replacement(
        root,
        request.previous_session_identifier,
        backend,
        consent=True,
        reviewed_record=pending_replacements(root)[0],
        audit=lambda _: None,
    )
    assert receipt.recovery_uncertain
    assert backend.commands == before
    assert backend.sessions == {"sync-new-456"}


def test_restart_before_termination_reconciles_original_without_mutation(tmp_path):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
    receipt = recover_replacement(
        root,
        request.previous_session_identifier,
        backend,
        consent=True,
        reviewed_record=pending_replacements(root)[0],
        audit=lambda _: None,
    )
    assert not receipt.recovery_uncertain
    assert backend.commands == []
    assert pending_replacements(root) == ()


def test_restart_restore_failure_keeps_created_exact_id_in_receipt(tmp_path):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
        journal.advance("terminating")
        backend.terminate_exact(request.previous_session_identifier)
    backend.verify = lambda *_args: False
    receipt = recover_replacement(
        root,
        request.previous_session_identifier,
        backend,
        consent=True,
        reviewed_record=pending_replacements(root)[0],
        audit=lambda _: None,
    )
    assert receipt.recovery_uncertain
    assert receipt.restore_attempted
    assert receipt.restored_session_identifier == "sync-restored-789"
    assert backend.sessions == {"sync-restored-789"}


@pytest.mark.parametrize("failure_stage", ["provenance", "settings", "completed"])
def test_metadata_failure_keeps_verified_native_session_and_replays_without_native_commands(
    tmp_path, monkeypatch, failure_stage
):
    import mutaui.adapters.settings as settings_module
    from mutaui.adapters.settings import load_settings, write_settings
    from mutaui.services.session_provenance import SessionProvenanceStore

    request, backend = _case()
    root = tmp_path / "journal"
    settings_file = tmp_path / "settings.json"
    write_settings(
        settings_file,
        {
            "session_prefs": {
                request.previous_session_identifier: {
                    "note": "old note",
                    "configuration_proposal": {"mode": "one-way-safe"},
                },
                "sync-new-456": {"note": "newer note"},
            },
            "favorites": {"sync": [request.previous_session_identifier], "forward": []},
        },
    )
    with monkeypatch.context() as patch:
        if failure_stage == "completed":
            advance = ReplacementJournal.advance

            def fail_completion(self, phase, **kwargs):
                if phase == "completed":
                    raise OSError("disk full")
                advance(self, phase, **kwargs)

            patch.setattr(ReplacementJournal, "advance", fail_completion)
        else:
            patch.setattr(
                SessionProvenanceStore if failure_stage == "provenance" else settings_module,
                "record" if failure_stage == "provenance" else "write_settings",
                lambda *_args: (_ for _ in ()).throw(OSError("disk full")),
            )
        with ReplacementJournal(root, request.previous_session_identifier) as journal:
            receipt = replace_non_project_session(
                request, backend, consent=True, audit=lambda _: None, journal=journal
            )
    assert receipt.verified
    assert receipt.recovery_uncertain
    assert backend.sessions == {"sync-new-456"}
    assert "disk full" in receipt.error
    committed = load_settings(settings_file).values
    assert committed["favorites"]["sync"] == [
        "sync-new-456" if failure_stage == "completed" else request.previous_session_identifier
    ]
    if failure_stage == "completed":
        # A user can edit the already-migrated metadata before replay. A
        # pending terminal receipt must not replay old values over those edits.
        committed["session_prefs"]["sync-new-456"]["note"] = "edited after commit"
        committed["favorites"]["sync"] = []
        write_settings(settings_file, committed)
    (reviewed,) = pending_replacements(root)
    assert reviewed.phase == "native-verified"
    commands = list(backend.commands)
    receipt = recover_replacement(
        root,
        request.previous_session_identifier,
        backend,
        consent=True,
        reviewed_record=reviewed,
        audit=lambda _: None,
    )
    assert receipt.verified
    assert not receipt.recovery_uncertain
    assert backend.commands == commands
    assert (
        SessionProvenanceStore(tmp_path / "session-provenance.json")
        .get("sync-new-456")
        .create_arguments
        == request.new_create_arguments
    )
    settings = load_settings(settings_file).values
    assert settings["favorites"]["sync"] == (
        [] if failure_stage == "completed" else ["sync-new-456"]
    )
    assert set(settings["session_prefs"]) == {"sync-new-456"}
    assert settings["session_prefs"]["sync-new-456"]["note"] == (
        "edited after commit" if failure_stage == "completed" else "newer note"
    )
    assert settings["session_prefs"]["sync-new-456"]["configuration_proposal"] == {}
    assert not pending_replacements(root)


def test_restored_session_gets_provenance_and_retains_proposal_before_receipt_closes(tmp_path):
    from mutaui.adapters.settings import load_settings, write_settings
    from mutaui.services.session_provenance import SessionProvenanceStore

    request, backend = _case()
    backend.fail_new_verify = True
    settings_file = tmp_path / "settings.json"
    prefs = {"note": "retain", "configuration_proposal": {"mode": "one-way-safe"}}
    write_settings(
        settings_file,
        {
            "session_prefs": {request.previous_session_identifier: prefs},
            "favorites": {"sync": [request.previous_session_identifier], "forward": []},
        },
    )
    with ReplacementJournal(tmp_path / "journal", request.previous_session_identifier) as journal:
        receipt = replace_non_project_session(
            request, backend, consent=True, audit=lambda _: None, journal=journal
        )
    assert receipt.restored_session_identifier == "sync-restored-789"
    assert not receipt.recovery_uncertain
    assert (
        SessionProvenanceStore(tmp_path / "session-provenance.json")
        .get("sync-restored-789")
        .create_arguments
        == request.old_create_arguments
    )
    settings = load_settings(settings_file).values
    assert set(settings["session_prefs"]) == {"sync-restored-789"}
    for key, value in prefs.items():
        assert settings["session_prefs"]["sync-restored-789"][key] == value
    assert settings["favorites"]["sync"] == ["sync-restored-789"]
