"""Previewed in-place edits for project-owned Mutagen configuration."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from mutaui.adapters.yaml_config import load_yaml_file
from mutaui.adapters.yaml_config_editor import (
    InvalidConfigForWrite,
    YAMLPreview,
    YAMLWriteResult,
    apply_yaml_edit,
    preview_yaml_text,
    validate_yaml_preview,
)
from mutaui.projects.native_project import (
    NativeProjectSnapshot,
    validate_native_project_text,
)


class ProjectEditError(ValueError):
    """Raised when a project YAML edit cannot be safely previewed or applied."""


@dataclass(frozen=True, slots=True)
class ProjectEditPreview:
    yaml_preview: YAMLPreview
    project_path: Path
    project_sha256: str
    proposed_sha256: str


@dataclass(frozen=True, slots=True)
class ProjectEditReceipt:
    write: YAMLWriteResult


def preview_project_yaml_edit(
    snapshot: NativeProjectSnapshot, proposed_text: str
) -> ProjectEditPreview:
    """Validate project semantics and preserve YAML comments in a byte-bound preview."""
    path = snapshot.path.expanduser().absolute()
    if path.name.casefold() not in {"mutagen.yml", "mutagen.yaml"}:
        raise ProjectEditError("Only a named mutagen.yml or mutagen.yaml can be edited.")
    if not snapshot.valid or snapshot.raw_text is None:
        raise ProjectEditError("An invalid or unreadable project cannot be edited.")
    valid, errors = validate_native_project_text(proposed_text)
    if not valid:
        raise ProjectEditError("Invalid proposed Mutagen project: " + "; ".join(errors))
    current = load_yaml_file(path)
    if not current.valid or current.sha256 != snapshot.sha256:
        raise ProjectEditError("Project changed since it was loaded; reload before editing.")
    try:
        preview = preview_yaml_text(current, proposed_text)
    except (OSError, ValueError) as exc:
        raise ProjectEditError(f"Project edit preview failed: {exc}") from exc
    return ProjectEditPreview(
        preview,
        path,
        snapshot.sha256,
        hashlib.sha256(preview.yaml_bytes).hexdigest(),
    )


def apply_project_yaml_edit(
    preview: ProjectEditPreview,
) -> ProjectEditReceipt:
    """Save a validated project edit while the exact source is still current."""
    try:
        validate_yaml_preview(preview.yaml_preview)
    except (InvalidConfigForWrite, AttributeError, TypeError) as exc:
        raise ProjectEditError(f"Project preview changed after review: {exc}") from exc
    yaml_preview = preview.yaml_preview
    if (
        preview.project_path != yaml_preview.provenance.path
        or preview.project_sha256 != yaml_preview.provenance.sha256
        or preview.proposed_sha256 != hashlib.sha256(yaml_preview.yaml_bytes).hexdigest()
    ):
        raise ProjectEditError("Project preview metadata does not match its YAML content.")
    valid, errors = validate_native_project_text(yaml_preview.yaml_text.lstrip("\ufeff"))
    if not valid:
        raise ProjectEditError("Invalid proposed Mutagen project: " + "; ".join(errors))
    target = preview.project_path.expanduser().absolute()
    if target.is_symlink():
        raise ProjectEditError("Native project became a symbolic link; edit refused.")
    current = load_yaml_file(target)
    if not current.valid or current.sha256 != preview.project_sha256:
        raise ProjectEditError("Native project changed after preview; no edit was applied.")

    result = apply_yaml_edit(preview.yaml_preview, keep_backup=False)
    return ProjectEditReceipt(result)
