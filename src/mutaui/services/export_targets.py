"""Shared destination protection for exports of application-managed state."""

from __future__ import annotations

from pathlib import Path

from mutaui.services.monitoring import check_history_export_destination


class ManagedExportProtectedDestination(ValueError):
    """The selected destination is an application-managed file."""


def check_managed_export_destination(
    target: Path, settings_file: Path, history_path: Path | str | None,
    *, target_identity: tuple[int, int] | None,
) -> None:
    """Check a resolved destination against managed names and observed inodes.

    The caller verifies the destination leaf and supplies its observed device
    and inode. Only path metadata is inspected; no managed content is opened.
    """
    protected = (
        settings_file,
        *(settings_file.with_name(name) for name in (
            "connection-profiles.json", "ignore-presets.json", "mutagen-projects.json",
            "session-provenance.json", "mutagen-project-actions.jsonl",
            "session-replacement-audit.jsonl",
        )),
    )
    message = (
        "Export cannot overwrite settings, saved profiles or other managed data. "
        "Choose a different file."
    )
    for path in protected:
        if target == path.resolve():
            raise ManagedExportProtectedDestination(message)
        if target_identity is not None:
            try:
                info = path.stat()
            except FileNotFoundError:
                continue
            if (info.st_dev, info.st_ino) == target_identity:
                raise ManagedExportProtectedDestination(message)

    # A custom active database may live outside the normal settings directory.
    history_paths: list[Path | str] = [settings_file.with_name("metrics.sqlite3")]
    if history_path is not None and str(history_path) not in (":memory:", str(history_paths[0])):
        history_paths.append(history_path)
    for path in history_paths:
        check_history_export_destination(path, target)
