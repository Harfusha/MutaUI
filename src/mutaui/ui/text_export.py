"""Atomic local exports and shared protection of managed application files."""

from __future__ import annotations

import stat
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QIODevice, QSaveFile

from mutaui.adapters.settings import settings_path
from mutaui.services.export_targets import (
    ManagedExportProtectedDestination, check_managed_export_destination,
)
from mutaui.ui.preferences import active_language, translate_text


def _verified_target(path: Path) -> Path:
    """Resolve the selected directory, refusing a linked or nonregular leaf."""
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        metadata = None
    if metadata is not None and (
        not stat.S_ISREG(metadata.st_mode)
        or getattr(metadata, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    ):
        raise ValueError("Choose a regular, non-linked export file.")
    try:
        return path.resolve()
    except RuntimeError as exc:
        raise ValueError("Could not verify the export destination.") from exc


def _check_destination(
    target: Path, settings_file: Path, history_path: Path | str | None,
) -> None:
    try:
        try:
            info = target.stat()
        except FileNotFoundError:
            identity = None
        else:
            identity = (info.st_dev, info.st_ino)
        check_managed_export_destination(
            target, settings_file, history_path, target_identity=identity,
        )
    except ManagedExportProtectedDestination as exc:
        raise ValueError(translate_text(str(exc), active_language())) from exc
    except RuntimeError as exc:
        raise ValueError("Could not verify the export destination.") from exc


@dataclass(frozen=True, slots=True)
class ReviewedExportDestination:
    """One selected destination, rechecked immediately before publication."""

    selected: Path
    target: Path
    settings_file: Path
    history_path: Path | str | None

    def recheck(self) -> None:
        # This is not an operating-system path lock against an unobserved race.
        if _verified_target(self.selected) != self.target or _verified_target(self.target) != self.target:
            raise ValueError("The export destination changed before saving.")
        _check_destination(self.target, self.settings_file, self.history_path)


def review_export_destination(
    path: Path | str, *, history_path: Path | str | None,
) -> ReviewedExportDestination:
    selected = Path(path)
    target = _verified_target(selected)
    settings_file = settings_path()
    _check_destination(target, settings_file, history_path)
    return ReviewedExportDestination(selected, target, settings_file, history_path)


def _publish_qsave(
    reviewed: ReviewedExportDestination, write: Callable[[QSaveFile], None],
) -> None:
    output = QSaveFile(str(reviewed.target))
    output.setDirectWriteFallback(False)
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(output.errorString() or "Could not open the export destination.")
    committed = False
    try:
        write(output)
        reviewed.recheck()
        if not output.commit():
            raise OSError(output.errorString() or "Could not commit the export.")
        committed = True
    finally:
        if not committed:
            with suppress(Exception):
                output.cancelWriting()


def write_text_export(path: Path | str, text: str, *, history_path: Path | str) -> None:
    """Publish exactly the provided UTF-8 bytes only after a complete Qt commit."""
    reviewed = review_export_destination(path, history_path=history_path)
    payload = text.encode("utf-8")

    def write(output: QSaveFile) -> None:
        if output.write(payload) != len(payload):
            raise OSError(output.errorString() or "Export write was incomplete.")

    _publish_qsave(reviewed, write)


def write_png_export(reviewed: ReviewedExportDestination, image: Any) -> None:
    """Encode the rendered image into an atomic Qt destination."""
    def write(output: QSaveFile) -> None:
        if not image.save(output, "PNG"):
            raise OSError("Could not save PNG image.")

    _publish_qsave(reviewed, write)
