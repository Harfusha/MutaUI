"""Fault-injection tests for exact-ID ownership and durable restart evidence."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace

import pytest

import mutaui.services.replacement_journal as journal_module
from mutaui.services.replacement import (
    MutagenReplacementBackend,
    ReplacementCreateError,
    replace_non_project_session,
)
from mutaui.services.replacement_journal import (
    ReplacementJournal,
    ReplacementJournalError,
    pending_replacements,
    recover_replacement,
)
from mutaui.services.session_provenance import SessionProvenanceStore
from tests.test_replacement import _case


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("envelope", []),
        ("schema_version", 2),
        ("record", {"phase": "restoring"}),
        ("transaction_id", "../../different-transaction"),
        ("operation_phase", "resume"),
        ("source_sha256", "unverified"),
        ("old_create_arguments", ["sync", "terminate", "--all", "unused"]),
        ("new_create_arguments", ["sync", "create", "/a", "/b", "--all=true"]),
        ("old_configuration", []),
        ("previous_paused", "false"),
        ("outcome_uncertain", 0),
        ("restored_identifier", "--all"),
        ("error", ["incomplete write"]),
        ("new_configuration", {"pollingInterval": float("nan")}),
    ],
)
def test_corrupt_recovery_evidence_never_reaches_native_commands_or_leaks_lock(
    tmp_path, field, value
):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
        reviewed = journal.record
        original = journal.path.read_bytes()
        path = journal.path
    payload = json.loads(original)
    if field == "envelope":
        payload = value
    elif field in {"schema_version", "record"}:
        payload[field] = value
    else:
        payload["record"][field] = value
    corrupted = json.dumps(payload).encode()
    path.write_bytes(corrupted)
    audit = []

    with pytest.raises(ReplacementJournalError, match="invalid"):
        recover_replacement(
            root,
            request.previous_session_identifier,
            backend,
            consent=True,
            reviewed_record=reviewed,
            audit=audit.append,
        )
    assert backend.commands == []
    assert audit == []
    assert path.read_bytes() == corrupted
    assert not (tmp_path / "session-provenance.json").exists()

    # After the operator restores the original bytes, another worker can read
    # them. Testing a different thread catches a leaked reentrant profile lock.
    path.write_bytes(original)

    def read_after_repair():
        with ReplacementJournal(root, request.previous_session_identifier) as recovered:
            return recovered.record

    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(read_after_repair).result(timeout=5) == reviewed


def test_terminal_retention_preserves_every_pending_replacement(tmp_path, monkeypatch):
    request, backend = _case()
    root = tmp_path / "journal"
    pending_id = request.previous_session_identifier
    with ReplacementJournal(root, pending_id) as journal:
        journal.begin(request)
    monkeypatch.setattr(journal_module, "COMPLETED_RETENTION", 3)
    for index in range(8):
        identifier = f"sync-finished-{index}"
        with ReplacementJournal(root, identifier) as journal:
            journal.begin(replace(request, previous_session_identifier=identifier))
            journal.advance("aborted")

    assert {record.session_identifier for record in pending_replacements(root)} == {pending_id}
    assert len(list(root.glob("*.json"))) == 4
    assert backend.commands == []


def test_full_journal_blocks_destructive_replacement_and_preserves_existing_records(
    tmp_path, monkeypatch
):
    request, backend = _case()
    root = tmp_path / "journal"
    monkeypatch.setattr(journal_module, "MAX_RECORDS", 2)
    for identifier in ("sync-pending-one", "sync-pending-two"):
        with ReplacementJournal(root, identifier) as journal:
            journal.begin(replace(request, previous_session_identifier=identifier))
    original = {path.name: path.read_bytes() for path in root.glob("*.json")}
    with (
        ReplacementJournal(root, request.previous_session_identifier) as journal,
        pytest.raises(ReplacementJournalError, match="full"),
    ):
        replace_non_project_session(
            request, backend, consent=True, audit=lambda _: None, journal=journal
        )
    assert backend.commands == []
    assert {path.name: path.read_bytes() for path in root.glob("*.json")} == original


@pytest.mark.parametrize("phase", ["preflight", "terminate", "postcheck", "restore"])
def test_audit_failure_preserves_actual_native_result_and_never_triggers_extra_recreate(
    tmp_path, phase
):
    request, backend = _case()
    backend.fail_new_verify = phase == "restore"

    def audit(event):
        if event.phase == phase:
            raise OSError("audit volume unavailable")

    with ReplacementJournal(tmp_path / "journal", request.previous_session_identifier) as journal:
        if phase == "preflight":
            with pytest.raises(OSError, match="audit volume unavailable"):
                replace_non_project_session(
                    request, backend, consent=True, audit=audit, journal=journal
                )
            assert backend.commands == []
            return
        receipt = replace_non_project_session(
            request, backend, consent=True, audit=audit, journal=journal
        )

    expected_id = "sync-restored-789" if phase == "restore" else "sync-new-456"
    assert backend.sessions == {expected_id}
    assert not receipt.recovery_uncertain
    assert receipt.verified is (phase != "restore")
    assert "Audit write failed" in receipt.error
    assert [command[0] for command in backend.commands].count("create") == (
        2 if phase == "restore" else 1
    )
    assert not pending_replacements(tmp_path / "journal")


@pytest.mark.parametrize("failed_phase", ["failed", "aborted"])
def test_failure_record_write_error_does_not_recreate_an_original_that_still_exists(
    tmp_path, monkeypatch, failed_phase
):
    request, backend = _case()
    backend.fail_terminate_identifier = request.previous_session_identifier
    with ReplacementJournal(tmp_path / "journal", request.previous_session_identifier) as journal:
        advance = journal.advance

        def fail_record(phase, **kwargs):
            if phase == failed_phase:
                raise OSError("journal storage unavailable")
            advance(phase, **kwargs)

        monkeypatch.setattr(journal, "advance", fail_record)
        receipt = replace_non_project_session(
            request, backend, consent=True, audit=lambda _: None, journal=journal
        )

    assert receipt.recovery_uncertain
    assert not receipt.verified
    assert backend.sessions == {request.previous_session_identifier}
    assert backend.commands == [("terminate", request.previous_session_identifier)]


def test_known_replacement_that_survives_cleanup_blocks_restore_create(tmp_path):
    request, backend = _case()
    backend.fail_new_verify = True
    terminate = backend.terminate_exact

    def leave_new_session_present(identifier):
        if identifier == "sync-new-456":
            backend.commands.append(("terminate", identifier))
            return
        terminate(identifier)

    backend.terminate_exact = leave_new_session_present
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        receipt = replace_non_project_session(
            request, backend, consent=True, audit=lambda _: None, journal=journal
        )
    assert receipt.recovery_uncertain
    assert not receipt.restore_attempted
    assert backend.sessions == {"sync-new-456"}
    assert [command[0] for command in backend.commands].count("create") == 1
    (record,) = pending_replacements(root)
    assert record.new_identifier == "sync-new-456"
    assert record.phase == "cleaning"


def test_unverified_restore_is_retained_for_fresh_review_without_resuming(tmp_path):
    request, backend = _case()
    backend.verify = lambda *_args: False
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        receipt = replace_non_project_session(
            request, backend, consent=True, audit=lambda _: None, journal=journal
        )
    assert receipt.recovery_uncertain
    assert receipt.restored_session_identifier == "sync-restored-789"
    assert backend.sessions == {"sync-restored-789"}
    assert not any(command[0] == "resume" for command in backend.commands)
    (record,) = pending_replacements(root)
    assert record.phase == "restore-unverified"
    before = list(backend.commands)
    retried = recover_replacement(
        root,
        request.previous_session_identifier,
        backend,
        consent=True,
        reviewed_record=record,
        audit=lambda _: None,
    )
    assert retried.recovery_uncertain
    assert "Known restore does not match" in retried.error
    assert backend.commands == before


@pytest.mark.parametrize("paused", [False, True])
def test_verified_restore_metadata_failure_is_replayed_without_native_mutation(
    tmp_path, monkeypatch, paused
):
    request, backend = _case()
    request = replace(request, previous_paused=paused)
    backend.fail_new_verify = True
    root = tmp_path / "journal"
    with monkeypatch.context() as patch:
        patch.setattr(
            SessionProvenanceStore,
            "record",
            lambda *_args: (_ for _ in ()).throw(OSError("metadata disk full")),
        )
        with ReplacementJournal(root, request.previous_session_identifier) as journal:
            receipt = replace_non_project_session(
                request, backend, consent=True, audit=lambda _: None, journal=journal
            )
    assert receipt.recovery_uncertain
    assert receipt.restored_session_identifier == "sync-restored-789"
    assert backend.sessions == {"sync-restored-789"}
    before = list(backend.commands)
    (record,) = pending_replacements(root)
    assert record.phase == "restore-native-verified"
    recovered = recover_replacement(
        root,
        request.previous_session_identifier,
        backend,
        consent=True,
        reviewed_record=record,
        audit=lambda _: None,
    )
    assert not recovered.recovery_uncertain
    assert recovered.restored_session_identifier == "sync-restored-789"
    assert backend.commands == before
    assert SessionProvenanceStore(tmp_path / "session-provenance.json").get("sync-restored-789")
    assert not pending_replacements(root)


@pytest.mark.parametrize("journal_write_fails", [False, True])
def test_restart_restore_create_error_preserves_returned_id_for_later_verification(
    tmp_path, monkeypatch, journal_write_fails
):
    request, backend = _case()
    root = tmp_path / "journal"
    with ReplacementJournal(root, request.previous_session_identifier) as journal:
        journal.begin(request)
        journal.advance("terminating")
        backend.terminate_exact(request.previous_session_identifier)
    create = backend.create

    def created_but_inventory_unavailable(arguments):
        identifier = create(arguments)
        raise ReplacementCreateError("inventory unavailable", created_identifier=identifier)

    backend.create = created_but_inventory_unavailable
    if journal_write_fails:
        advance = ReplacementJournal.advance

        def fail_returned_id_write(self, phase, **kwargs):
            if phase == "restore-unverified":
                raise OSError("journal volume unavailable")
            advance(self, phase, **kwargs)

        monkeypatch.setattr(ReplacementJournal, "advance", fail_returned_id_write)
    receipt = recover_replacement(
        root,
        request.previous_session_identifier,
        backend,
        consent=True,
        reviewed_record=pending_replacements(root)[0],
        audit=lambda _: None,
    )
    assert receipt.recovery_uncertain
    assert receipt.restored_session_identifier == "sync-restored-789"
    (record,) = pending_replacements(root)
    assert record.restored_identifier == (None if journal_write_fails else "sync-restored-789")
    before = list(backend.commands)
    recovered = recover_replacement(
        root,
        request.previous_session_identifier,
        backend,
        consent=True,
        reviewed_record=record,
        audit=lambda _: None,
    )
    if journal_write_fails:
        assert "journal volume unavailable" in receipt.error
        assert recovered.recovery_uncertain
        assert "create outcome is unknown" in recovered.error
        assert backend.commands == before
    else:
        assert not recovered.recovery_uncertain
        assert backend.commands == [*before, ("resume", "sync-restored-789")]
    assert backend.sessions == {"sync-restored-789"}


@pytest.mark.parametrize(
    ("scenario", "known_id"),
    [
        ("existing", None),
        ("ambiguous_reply", None),
        ("missing", "sync-returned"),
        ("duplicate", "sync-returned"),
        ("unreadable", "sync-returned"),
        ("wrong_endpoint", "sync-returned"),
        ("wrong_name", "sync-returned"),
        ("not_paused", "sync-returned"),
    ],
)
def test_create_error_ownership_uses_only_the_returned_new_id(scenario, known_id):
    existing = [{"identifier": "sync-returned"}] if scenario == "existing" else []
    created = {
        "identifier": "sync-returned",
        "name": "reviewed",
        "paused": True,
        "alpha": {"protocol": 0, "path": "/alpha"},
        "beta": {"protocol": 0, "path": "/beta"},
    }
    if scenario == "wrong_endpoint":
        created["beta"]["path"] = "/different"
    elif scenario == "wrong_name":
        created["name"] = "unreviewed"
    elif scenario == "not_paused":
        created["paused"] = False
    calls = []

    def inventory(_kind):
        if not calls:
            return existing
        if scenario == "unreadable":
            raise OSError("daemon unavailable after create")
        return [] if scenario == "missing" else [created] * (2 if scenario == "duplicate" else 1)

    def command(arguments, **_kwargs):
        calls.append(tuple(arguments))
        return "Created session sync-returned" + (
            "\nCreated session sync-other" if scenario == "ambiguous_reply" else ""
        )

    backend = MutagenReplacementBackend(SimpleNamespace(list_sessions=inventory, command=command))
    with pytest.raises(ReplacementCreateError) as failure:
        backend.create(("sync", "create", "--paused", "--name=reviewed", "/alpha", "/beta"))
    assert failure.value.created_identifier == known_id
    assert failure.value.outcome_uncertain is (known_id is None)
    assert len(calls) == 1
    assert calls[0][:2] == ("sync", "create")


def test_duplicate_original_id_is_rejected_before_exact_termination():
    commands = []
    original = {"identifier": "sync-exact-123"}
    client = SimpleNamespace(
        list_sessions=lambda _kind: [original, dict(original)],
        command=lambda arguments, **_kwargs: commands.append(arguments),
    )
    with pytest.raises(ValueError, match="duplicate exact"):
        MutagenReplacementBackend(client).terminate_exact("sync-exact-123")
    assert commands == []
