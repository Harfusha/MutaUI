"""Recoverable transactions for the local files in a portable import.

All serialization and validation happens in a disposable staging directory. A
private, flushed journal records exact before/after generations before any live
file is replaced. Startup rolls back an interrupted import only when every file
still belongs to one of those generations. External edits are preserved for review.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from mutaui.adapters.private_files import (
    atomic_private_write,
    exclusive_private_write,
    flush_directory,
    profile_lock,
    publish_private_file,
    read_private_bytes,
)

JOURNAL_NAME = ".portable-import-transaction.json"
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_JOURNAL_BYTES = 128 * 1024 * 1024


class PortableImportRecoveryError(OSError):
    """An interrupted import cannot be recovered without overwriting other data."""


def _names(settings_file: Path) -> tuple[str, ...]:
    return (
        "connection-profiles.json",
        "ignore-presets.json",
        "mutagen-projects.json",
        settings_file.name,
        settings_file.name + ".last-valid.bak",
    )


def _read(path: Path) -> bytes | None:
    return read_private_bytes(path, limit=MAX_FILE_BYTES)


def _encode(data: bytes | None) -> str | None:
    return base64.b64encode(data).decode("ascii") if data is not None else None


def _decode(value: object) -> bytes | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Invalid import recovery payload.")
    data = base64.b64decode(value, validate=True)
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("Import recovery payload exceeds its size limit.")
    return data


def _journal_bytes(payload: dict[str, Any]) -> bytes:
    unsigned = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return json.dumps(
        {**payload, "checksum": hashlib.sha256(unsigned).hexdigest()},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _load_journal(settings_file: Path) -> tuple[str, dict[str, tuple[bytes | None, bytes]]]:
    path = settings_file.parent / JOURNAL_NAME
    try:
        raw = read_private_bytes(path, limit=MAX_JOURNAL_BYTES)
        if raw is None:
            raise ValueError("Import recovery journal disappeared.")
        payload = json.loads(raw)
        if not isinstance(payload, dict) or set(payload) != {
            "schema_version",
            "state",
            "files",
            "checksum",
        }:
            raise ValueError("Invalid import recovery journal structure.")
        checksum = payload.pop("checksum")
        unsigned = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if checksum != hashlib.sha256(unsigned).hexdigest():
            raise ValueError("Import recovery journal checksum mismatch.")
        state = payload["state"]
        if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
            raise ValueError("Unsupported import recovery journal schema.")
        if state not in {"prepared", "committed"}:
            raise ValueError("Invalid import recovery journal state.")
        entries = payload["files"]
        if (
            not isinstance(entries, dict)
            or not entries
            or set(entries) - set(_names(settings_file))
        ):
            raise ValueError("Invalid import recovery file list.")
        files = {}
        for name, value in entries.items():
            if not isinstance(value, dict) or set(value) != {"before", "after"}:
                raise ValueError("Invalid import recovery file record.")
            before, after = _decode(value["before"]), _decode(value["after"])
            if after is None:
                raise ValueError("Import recovery requires a staged replacement.")
            files[name] = (before, after)
        return state, files
    except (ValueError, TypeError, RecursionError, binascii.Error, OSError) as exc:
        raise PortableImportRecoveryError(
            f"Portable import recovery journal is unreadable; files were preserved: {exc}"
        ) from exc


def _rollback(settings_file: Path, files: Mapping[str, tuple[bytes | None, bytes]]) -> None:
    directory = settings_file.parent
    # Inspect the complete transaction before restoring anything. A newer edit in
    # any participant requires review of the transaction as a whole.
    current = {name: _read(directory / name) for name in files}
    conflicts = [name for name, pair in files.items() if current[name] not in pair]
    if conflicts:
        raise PortableImportRecoveryError(
            "Portable import recovery found newer external changes in "
            + ", ".join(conflicts)
            + "; all files and the recovery journal were preserved for review."
        )
    for name, (before, after) in reversed(tuple(files.items())):
        target = directory / name
        if current[name] == before:
            continue
        # Recheck at the write boundary, in addition to the cooperating-writer lock.
        if _read(target) != after:
            raise PortableImportRecoveryError(
                f"Portable import recovery found a concurrent change in {name}; preserved it."
            )
        if before is None:
            target.unlink()
            flush_directory(directory)
        else:
            atomic_private_write(target, before)


def recover_portable_import(settings_file: str | Path) -> bool:
    """Finish/rollback an interrupted import before the profile is opened."""
    settings_file = Path(settings_file)
    journal = settings_file.parent / JOURNAL_NAME
    if not journal.exists() and not journal.is_symlink():
        return False
    with profile_lock(settings_file.parent):
        state, files = _load_journal(settings_file)
        if state == "prepared":
            _rollback(settings_file, files)
        elif any(
            _read(settings_file.parent / name) != after for name, (_before, after) in files.items()
        ):
            raise PortableImportRecoveryError(
                "Committed portable import has changed files; all files and the journal were preserved for review."
            )
        journal.unlink()
        flush_directory(settings_file.parent)
    return True


def _commit(
    settings_file: Path,
    original: Mapping[str, bytes | None],
    staged: Mapping[str, bytes | None],
) -> None:
    directory = settings_file.parent
    files: dict[str, tuple[bytes | None, bytes]] = {}
    for name, before in original.items():
        after = staged[name]
        if after != before:
            if after is None:
                raise ValueError("Portable imports cannot delete local data files.")
            files[name] = (before, after)
    if not files:
        return
    if any(_read(directory / name) != before for name, before in original.items()):
        raise PortableImportRecoveryError(
            "Local data changed during import; no files were changed."
        )
    journal = directory / JOURNAL_NAME
    payload = {
        "schema_version": 1,
        "state": "prepared",
        "files": {
            name: {"before": _encode(before), "after": _encode(after)}
            for name, (before, after) in files.items()
        },
    }
    publish_private_file(journal, _journal_bytes(payload))
    try:
        transaction_id = uuid4().hex
        for name, (before, _after) in files.items():
            if before is not None:
                exclusive_private_write(
                    directory / f"{name}.pre-import.{transaction_id}.bak", before
                )
        for name, (before, after) in files.items():
            target = directory / name
            if _read(target) != before:
                raise PortableImportRecoveryError(f"Local data changed during import: {name}.")
            atomic_private_write(target, after)
        # Recheck all participants before recording success, including untouched data.
        if any(_read(directory / name) != after for name, after in staged.items()):
            raise PortableImportRecoveryError("Local data changed before import could commit.")
        payload["state"] = "committed"
        atomic_private_write(journal, _journal_bytes(payload))
    except Exception as exc:
        # Replacement of the commit marker can succeed before directory flushing
        # fails. Once published, it is authoritative: never roll back under a
        # committed marker. Preserve uncertain durability for startup verification.
        state, _recorded_files = _load_journal(settings_file)
        if state == "committed":
            raise PortableImportRecoveryError(
                f"Import files were committed but confirmation failed; recovery journal retained: {exc}"
            ) from exc
        try:
            _rollback(settings_file, files)
        except OSError as recovery_exc:
            raise PortableImportRecoveryError(
                f"Import failed ({exc}); recovery requires review: {recovery_exc}"
            ) from exc
        journal.unlink()
        flush_directory(directory)
        raise
    journal.unlink()
    flush_directory(directory)


@contextmanager
def staged_portable_import(settings_file: str | Path) -> Iterator[Path]:
    """Yield isolated copies; commit their validated results on successful exit."""
    settings_file = Path(settings_file)
    with profile_lock(settings_file.parent):
        recover_portable_import(settings_file)
        original = {name: _read(settings_file.parent / name) for name in _names(settings_file)}
        with tempfile.TemporaryDirectory(prefix="mutaui-portable-import-") as temporary:
            stage = Path(temporary)
            for name, contents in original.items():
                if contents is not None:
                    exclusive_private_write(stage / name, contents)
            yield stage
            staged = {name: _read(stage / name) for name in original}
            _commit(settings_file, original, staged)
