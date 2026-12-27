"""Portable bookmark import path observations, using only disposable local fixtures."""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from mutaui.projects import native_project as native
from mutaui.projects.native_project import ProjectReference, ProjectReferenceStore, ProjectStoreError
from mutaui.services import portable_projects as portable


def reference(base: Path, identifier: str) -> ProjectReference:
    return ProjectReference(identifier, identifier, str(base / f"{identifier}.yml"), "2026-01-02")


def records(items: list[ProjectReference]) -> list[dict[str, str]]:
    return [portable.project_reference_record(item) for item in items]


class PortableProjectPathIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = ProjectReferenceStore(self.root / "references.json")

    def test_bulk_create_resolves_each_path_a_bounded_number_of_times(self) -> None:
        existing = [reference(self.root, f"existing-{i}") for i in range(128)]
        incoming = [reference(self.root, f"new-{i}") for i in range(128)]
        self.store._save(existing)
        key = native._reference_path_key
        paths: list[str] = []

        def observed(path: str) -> str:
            paths.append(path)
            return key(path)

        with patch.object(native, "_reference_path_key", observed), patch.object(
            portable, "_reference_path_key", observed
        ), patch.object(native, "load_native_project", side_effect=AssertionError("read project content")):
            outcomes = portable.apply_project_import(
                self.store, records(incoming), {item.id: "create" for item in incoming}
            )
        self.assertEqual(outcomes, ("create",) * len(incoming))
        self.assertEqual(self.store.references, existing + incoming)
        # One fresh-store observation for existing paths, one apply observation
        # and one pre-save recheck for each resulting path. No nested realpath.
        self.assertLessEqual(len(paths), len(existing) + 2 * len(existing + incoming))
        self.assertEqual(ProjectReferenceStore(self.store.path).references, existing + incoming)

    def test_replace_frees_the_old_path_for_a_later_explicit_create(self) -> None:
        original = reference(self.root, "old")
        untouched = reference(self.root, "untouched")
        self.store._save([original, untouched])
        moved = replace(original, path=str(self.root / "moved.yml"))
        reuse = ProjectReference("new", "New", original.path, "2026-01-03")
        self.assertEqual(
            portable.apply_project_import(
                self.store, records([moved, reuse]), {"old": "merge", "new": "create"}
            ),
            ("merge", "create"),
        )
        self.assertEqual(self.store.references, [moved, untouched, reuse])
        again = replace(moved, name="Renamed")
        self.assertEqual(
            portable.apply_project_import(self.store, records([again]), {"old": "merge"}),
            ("merge",),
        )
        self.assertEqual(self.store.references, [again, untouched, reuse])

    def test_duplicate_paths_and_stale_store_preserve_all_saved_bytes(self) -> None:
        original = reference(self.root, "old")
        self.store._save([original])
        before = self.store.path.read_bytes()
        new = reference(self.root, "new")
        duplicate = replace(new, id="duplicate")
        with self.assertRaisesRegex(ProjectStoreError, "exact path"):
            portable.apply_project_import(
                self.store, records([new, duplicate]), {"new": "create", "duplicate": "create"}
            )
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual(self.store.references, [original])
        other = ProjectReferenceStore(self.store.path)
        other._save([original, reference(self.root, "external")])
        external = other.path.read_bytes()
        with self.assertRaisesRegex(ProjectStoreError, "changed after preview"):
            portable.apply_project_import(self.store, records([new]), {"new": "create"})
        self.assertEqual(self.store.path.read_bytes(), external)

    def test_selected_alias_retargeting_is_refused_before_any_save(self) -> None:
        original = reference(self.root, "old")
        self.store._save([original])
        before = self.store.path.read_bytes()
        first, second = self.root / "first", self.root / "second"
        first.mkdir()
        second.mkdir()
        alias = self.root / "selected"
        try:
            alias.symlink_to(first, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Disposable symlink creation unavailable")
        incoming = reference(alias, "new")
        real_key = portable._reference_path_key
        calls = 0

        def observed(path: str) -> str:
            nonlocal calls
            if path == incoming.path:
                calls += 1
                if calls == 2:
                    alias.unlink()
                    alias.symlink_to(second, target_is_directory=True)
            return real_key(path)

        with patch.object(portable, "_reference_path_key", observed):
            with self.assertRaisesRegex(ProjectStoreError, "paths changed after preview"):
                portable.apply_project_import(self.store, records([incoming]), {"new": "create"})
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual(self.store.references, [original])
        self.assertEqual(calls, 2)
        # A fresh explicit review of the now-stable alias remains an ordinary import.
        self.assertEqual(
            portable.apply_project_import(self.store, records([incoming]), {"new": "create"}),
            ("create",),
        )
        self.assertEqual(self.store.references, [original, incoming])

    def test_incoming_aliases_resolve_to_one_path_and_never_partially_publish(self) -> None:
        target = self.root / "target"
        target.mkdir()
        alias = self.root / "alias"
        try:
            alias.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Disposable symlink creation unavailable")
        first = reference(target, "new")
        second = ProjectReference("another", "Another", str(alias / "new.yml"), "2026-01-03")
        with self.assertRaisesRegex(ProjectStoreError, "exact path"):
            portable.apply_project_import(
                self.store, records([first, second]), {"new": "create", "another": "create"}
            )
        self.assertFalse(self.store.path.exists())
        self.assertEqual(self.store.references, [])
        self.assertEqual(
            portable.apply_project_import(self.store, records([first, second]), {"another": "create"}),
            ("skip", "create"),
        )
        self.assertEqual(self.store.references, [second])

    def test_repeated_id_create_keeps_existing_record_and_fresh_unique_id(self) -> None:
        original = reference(self.root, "old")
        self.store._save([original])
        incoming = replace(original, path=str(self.root / "new.yml"))
        before = self.store.path.read_bytes()
        with patch.object(portable, "uuid4", return_value=type("Collision", (), {"hex": "old"})()):
            with self.assertRaisesRegex(ProjectStoreError, "unique project reference ID"):
                portable.apply_project_import(self.store, records([incoming]), {"old": "create"})
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual(
            portable.apply_project_import(self.store, records([incoming]), {"old": "create"}),
            ("create",),
        )
        self.assertEqual(self.store.references[0], original)
        self.assertEqual(self.store.references[1].path, incoming.path)
        self.assertNotEqual(self.store.references[1].id, original.id)
