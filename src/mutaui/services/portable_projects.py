"""Reviewed import of project bookmarks; project files and hooks are never executed."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Literal
from uuid import uuid4

from mutaui.projects.native_project import (
    ProjectReference,
    ProjectReferenceStore,
    ProjectStoreError,
    _reference_path_key,
    load_project_references,
)

REDACTED_PROJECT_PATH = "[redacted-local-path]"
MAX_PROJECT_REFERENCES = 1000


@dataclass(frozen=True, slots=True)
class ProjectImportPreview:
    reference: ProjectReference
    action: Literal["create", "merge", "skip", "conflict", "unavailable"]
    reason: str
    can_create: bool = False


def project_reference_record(reference: ProjectReference) -> dict[str, str]:
    return {
        "id": reference.id,
        "name": reference.name,
        "path": reference.path,
        "created_at": reference.created_at,
    }


def parse_portable_project_reference(value: object) -> ProjectReference:
    if not isinstance(value, dict) or set(value) != {"id", "name", "path", "created_at"}:
        raise ProjectStoreError("Portable project reference has unknown or missing fields.")
    limits = {"id": 80, "name": 120, "path": 4096, "created_at": 128}
    for key, limit in limits.items():
        item = value[key]
        if (
            not isinstance(item, str)
            or not item.strip()
            or len(item) > limit
            or any(ord(char) < 32 for char in item)
        ):
            raise ProjectStoreError(f"Portable project reference {key} is invalid.")
    path = value["path"]
    if path != REDACTED_PROJECT_PATH and not (
        PurePosixPath(path).is_absolute() or PureWindowsPath(path).is_absolute()
    ):
        raise ProjectStoreError("Portable project paths must be absolute or explicitly redacted.")
    return ProjectReference(value["id"], value["name"].strip(), path, value["created_at"])


def parse_portable_project_references(values: object) -> tuple[ProjectReference, ...]:
    if not isinstance(values, list) or len(values) > MAX_PROJECT_REFERENCES:
        raise ProjectStoreError("Portable project references must contain at most 1,000 records.")
    references = tuple(parse_portable_project_reference(value) for value in values)
    if len({item.id for item in references}) != len(references):
        raise ProjectStoreError("Portable project reference IDs must be unique.")
    return references


def preview_project_import(
    incoming: object,
    existing: list[ProjectReference] | tuple[ProjectReference, ...],
    local_paths: dict[str, str] | None = None,
) -> tuple[ProjectImportPreview, ...]:
    return _preview_project_import(incoming, existing, local_paths, _reference_path_key)


def _preview_project_import(
    incoming: object,
    existing: list[ProjectReference] | tuple[ProjectReference, ...],
    local_paths: dict[str, str] | None,
    path_key: Callable[[str], str],
) -> tuple[ProjectImportPreview, ...]:
    references = parse_portable_project_references(incoming)
    local_paths = local_paths or {}
    if set(local_paths) - {item.id for item in references}:
        raise ProjectStoreError("Project path choices must identify imported references.")
    by_id = {item.id: item for item in existing}
    by_path = {path_key(item.path): item for item in existing}
    preview = []
    for item in references:
        if item.id in local_paths:
            item = parse_portable_project_reference(
                {**project_reference_record(item), "path": local_paths[item.id]}
            )
        if item.path == REDACTED_PROJECT_PATH or not Path(item.path).is_absolute():
            preview.append(
                ProjectImportPreview(
                    item,
                    "unavailable",
                    "Choose a local project file before importing this reference.",
                )
            )
            continue
        same_id = by_id.get(item.id)
        same_path = by_path.get(path_key(item.path))
        if same_path is not None and (same_id is None or same_path.id != same_id.id):
            preview.append(
                ProjectImportPreview(
                    item, "skip", "This project path is already listed under another ID."
                )
            )
        elif same_id is not None and same_id.name == item.name and same_path is not None:
            preview.append(
                ProjectImportPreview(item, "skip", "The same project reference already exists.")
            )
        elif same_id is not None:
            preview.append(
                ProjectImportPreview(
                    item,
                    "conflict",
                    "This stable project ID has a different name or path.",
                    same_path is None,
                )
            )
        else:
            preview.append(
                ProjectImportPreview(
                    item,
                    "create",
                    "Adds a local reference only; project files and hooks remain unchanged.",
                    True,
                )
            )
    return tuple(preview)


def apply_project_import(
    store: ProjectReferenceStore,
    incoming: object,
    choices: dict[str, str],
    local_paths: dict[str, str] | None = None,
) -> tuple[str, ...]:
    fresh = load_project_references(store.path)
    if not fresh.valid or list(fresh.references) != store.references:
        raise ProjectStoreError(
            "Project references changed after preview; reload and review again."
        )
    # Canonical paths are filesystem observations. Share one observation per
    # exact spelling during this apply only; never cache across reviews.
    path_keys: dict[str, str] = {}

    def path_key(path: str) -> str:
        if path not in path_keys:
            path_keys[path] = _reference_path_key(path)
        return path_keys[path]

    preview = _preview_project_import(incoming, store.references, local_paths, path_key)
    if set(choices) - {item.reference.id for item in preview}:
        raise ProjectStoreError("Project choices must identify imported references.")
    result = list(store.references)
    by_path = {path_key(item.path): item for item in result}
    if len(by_path) != len(result):
        raise ProjectStoreError("Project paths changed after preview; reload and review again.")
    by_id = {item.id: index for index, item in enumerate(result)}
    outcomes = []
    for item in preview:
        choice = choices.get(item.reference.id, "skip")
        if choice not in {"create", "merge", "skip"}:
            raise ProjectStoreError("Invalid project reference import choice.")
        if choice == "skip":
            outcomes.append("skip")
            continue
        if item.action == "unavailable":
            raise ProjectStoreError("Choose a local absolute project path before importing.")
        if choice == "merge" and item.action != "conflict":
            raise ProjectStoreError(
                "Replace is available only for a conflicting stable project ID."
            )
        key = path_key(item.reference.path)
        other = by_path.get(key)
        if other is not None and not (choice == "merge" and other.id == item.reference.id):
            raise ProjectStoreError("A project reference for this exact path already exists.")
        if choice == "merge":
            position = by_id[item.reference.id]
            del by_path[path_key(result[position].path)]
            reference = item.reference
            result[position] = reference
        else:
            reference = item.reference
            if reference.id in by_id:
                reference = replace(reference, id=uuid4().hex)
                if reference.id in by_id:
                    raise ProjectStoreError("Could not allocate a unique project reference ID.")
            by_id[reference.id] = len(result)
            result.append(reference)
        by_path[key] = reference
        outcomes.append(choice)
    if result != store.references:
        # Re-observe the actual paths once before the existing store CAS.
        # This is not a filesystem-wide lock; reject any observed retargeting.
        if any(_reference_path_key(item.path) != path_key(item.path) for item in result):
            raise ProjectStoreError("Project paths changed after preview; reload and review again.")
        store._save(result)
    return tuple(outcomes)
