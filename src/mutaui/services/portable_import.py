"""Stage and apply selected files from a portable settings import."""

from __future__ import annotations

import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from mutaui.adapters.private_files import (
    atomic_private_write,
    exclusive_private_write,
    profile_lock,
    read_private_bytes,
)

MAX_FILE_BYTES = 8 * 1024 * 1024


class PortableImportError(OSError):
    """A selected local settings import could not be fully applied."""

    def __init__(self, message: str, *, partially_applied: bool = False) -> None:
        super().__init__(message)
        self.partially_applied = partially_applied


def _names(settings_file: Path) -> tuple[str, ...]:
    return (
        "connection-profiles.json",
        "ignore-presets.json",
        "mutagen-projects.json",
        settings_file.name,
    )


def _read(path: Path) -> bytes | None:
    return read_private_bytes(path, limit=MAX_FILE_BYTES)


def _commit(
    settings_file: Path,
    original: Mapping[str, bytes | None],
    staged: Mapping[str, bytes | None],
) -> None:
    directory = settings_file.parent
    changed = {name: staged[name] for name, before in original.items() if staged[name] != before}
    if not changed:
        return
    if any(contents is None for contents in changed.values()):
        raise ValueError("Portable imports cannot delete local data files.")
    if any(_read(directory / name) != before for name, before in original.items()):
        raise PortableImportError("Local data changed during import; no files were changed.")

    write_attempted = False
    try:
        for name, contents in changed.items():
            target = directory / name
            if _read(target) != original[name]:
                raise PortableImportError(f"Local data changed during import: {name}.")
            if contents is None:
                raise ValueError("Portable imports cannot delete local data files.")
            write_attempted = True
            atomic_private_write(target, contents)
    except OSError as exc:
        if write_attempted:
            raise PortableImportError(str(exc), partially_applied=True) from exc
        raise


@contextmanager
def staged_portable_import(settings_file: str | Path) -> Iterator[Path]:
    """Yield isolated copies, then atomically replace each changed local file."""
    settings_file = Path(settings_file)
    directory = settings_file.parent
    with profile_lock(directory):
        original = {name: _read(directory / name) for name in _names(settings_file)}
        with tempfile.TemporaryDirectory(prefix="mutaui-portable-import-") as temporary:
            stage = Path(temporary)
            for name, contents in original.items():
                if contents is not None:
                    exclusive_private_write(stage / name, contents)
            yield stage
            staged = {name: _read(stage / name) for name in original}
            _commit(settings_file, original, staged)
