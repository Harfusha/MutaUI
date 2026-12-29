"""Portable session favorite authority: actual source, wholly synthetic memory storage."""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import math
import sys
import types
import unittest
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = "src/mutaui/ui/controllers/session_actions_controller.py"
SETTINGS = "src/mutaui/adapters/settings.py"
PROFILES = "src/mutaui/services/sync_profiles.py"
SOURCES = globals().get("SOURCE_OVERRIDE") or {
    name: (ROOT / name).read_text(encoding="utf-8")
    for name in (CONTROLLER, SETTINGS, PROFILES)
}


def _node_name(node):
    if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
        return node.name
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return node.target.id
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id
    return None


def _selected(source, namespace, names, *, methods=None):
    nodes = []
    for node in ast.parse(source).body:
        if isinstance(node, ast.ImportFrom) and node.module == "__future__":
            nodes.append(node)
        if _node_name(node) in names:
            if isinstance(node, ast.ClassDef) and methods is not None and node.name == "SessionActionsMixin":
                node.body = [part for part in node.body if _node_name(part) in methods]
            nodes.append(node)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "<actual synthetic session favorite source>", "exec"), namespace)


class MemoryPath:
    @property
    def parent(self):
        return self

    def mkdir(self, **kwargs):
        assert kwargs == {"parents": True, "exist_ok": True}


class Storage:
    def __init__(self):
        self.path = MemoryPath()
        self.raw = None
        self.reads = 0
        self.writes = 0
        self.enter_lock = None
        self.before_read = None
        self.fail_write = False

    def read(self, path, **kwargs):
        assert path is self.path
        self.reads += 1
        if self.before_read:
            self.before_read(self)
        return self.raw

    @contextmanager
    def lock(self, path):
        assert path is self.path
        if self.enter_lock:
            self.enter_lock(self)
        yield

    def write(self, path, payload):
        assert path is self.path
        if self.fail_write:
            raise OSError("synthetic disk full")
        self.raw = payload
        self.writes += 1


def _harness(*, disk=None, onboarding=False, demo=False, language="en", absent=False):
    store = Storage()
    def no_proposals(*_args):
        raise AssertionError("This fixture never validates native proposals")
    profile_scope = {}
    _selected(SOURCES[PROFILES], profile_scope, {"PROFILES"})
    settings = types.ModuleType("_favorite_test_settings")
    sys.modules[settings.__name__] = settings
    settings.__dict__.update(
        copy=copy, hashlib=hashlib, json=json, math=math, dataclass=dataclass, Any=Any,
        Path=lambda _path: store.path, PROFILES=profile_scope["PROFILES"],
        validate_sync_proposal=no_proposals, validate_forward_proposal=no_proposals,
        read_private_bytes=store.read, profile_lock=store.lock, _atomic_write_bytes=store.write,
    )
    _selected(SOURCES[SETTINGS], settings.__dict__, {
        "CURRENT_SCHEMA_VERSION", "MAX_SETTINGS_BYTES", "DEFAULT_SETTINGS", "SettingsLoad",
        "SettingsValidationError", "ConcurrentSettingsChange", "_is_int", "validate_settings",
        "_validate_settings", "_decode_settings_source", "_read_settings_source", "load_settings",
        "_unique_reviewed_settings_object", "_reject_reviewed_settings_constant",
        "_finite_reviewed_settings_float", "_discards_settings_fields", "validate_settings_for_review",
        "load_settings_with_revision", "write_settings", "write_settings_if_unchanged",
        "_UNREVIEWED_SETTINGS_SOURCE", "_write_settings_locked",
    })
    base = copy.deepcopy(settings.DEFAULT_SETTINGS)
    if not absent:
        base["binary"] = "synthetic-mutagen"
        base["session_prefs"] = {"other": {"note": "retain", "notifications": False}}
        store.raw = json.dumps(base).encode() if disk is None else disk
    controller = types.ModuleType("_favorite_test_controller")
    sys.modules[controller.__name__] = controller
    controller.__dict__.update(
        copy=copy, dataclass=dataclass, Any=Any, Path=MemoryPath,
        load_settings_with_revision=settings.load_settings_with_revision,
        validate_settings_for_review=settings.validate_settings_for_review,
        write_settings_if_unchanged=settings.write_settings_if_unchanged,
        ConcurrentSettingsChange=settings.ConcurrentSettingsChange,
        write_settings=lambda data: settings.write_settings(store.path, data),
        settings_path=lambda: store.path, active_language=lambda: language,
        session_preflight_fingerprint=lambda rows: json.dumps(rows, sort_keys=True),
    )
    _selected(SOURCES[CONTROLLER], controller.__dict__, {
        "_SessionPreferencesReview", "_session_preferences_changed_message",
        "_load_reviewed_session_settings", "SessionActionsMixin",
    }, methods={"toggle_favorite", "_capture_session_preferences_review",
                "_session_preferences_review_current", "_save_session_preferences_review"})
    row = {"identifier": "sync-exact", "name": "  A synthetic session  ",
           "status": "watching", "alpha": {"path": "synthetic/a"}, "beta": {"path": "synthetic/b"}}

    class Window(controller.SessionActionsMixin):
        def selected_session(self, kind):
            return self.snapshot.sync[0] if kind == "sync" else self.snapshot.forward[0]
        def report_error(self, message):
            self.errors.append(message)
        def fill_table(self, *args):
            self.refreshes.append("fill")
        def filter_table(self, kind):
            self.refreshes.append("filter")
        def refresh_detail(self, kind):
            self.refreshes.append("detail")

    window = Window()
    window.conf = settings.load_settings(store.path).values
    if onboarding:
        window.conf["onboarding_completed"] = True
    window.favorites = {key: set(ids) for key, ids in window.conf["favorites"].items()}
    window._table_signatures = {"sync": "old-sync", "dashboard": "old-dashboard"}
    window.sync_table, window.forward_table = object(), object()
    window.snapshot = types.SimpleNamespace(sync=[row], forward=[{**row, "identifier": "forward-exact"}],
                                             binary=window.conf["binary"])
    window.client = types.SimpleNamespace(binary=window.conf["binary"])
    window.demo, window.errors, window.refreshes = demo, [], []
    store.reads = 0
    return settings, store, window


def _change_theme(store):
    external = json.loads(store.raw)
    external["theme"] = "dark" if external.get("theme") != "dark" else "light"
    store.raw = json.dumps(external).encode()


class SessionFavoriteReviewTests(unittest.TestCase):
    def assert_refused(self, store, window, previous, favorites, *, expected_bytes=None):
        self.assertEqual(store.writes, 0)
        if expected_bytes is not None:
            self.assertEqual(store.raw, expected_bytes)
        self.assertEqual(window.conf, previous)
        self.assertEqual(window.favorites, favorites)
        self.assertEqual(window._table_signatures, {"sync": "old-sync", "dashboard": "old-dashboard"})
        self.assertEqual(window.refreshes, [])
        self.assertEqual(len(window.errors), 1)

    def test_external_valid_settings_are_not_overwritten(self):
        _, store, window = _harness()
        _change_theme(store)
        previous, favorites, raw = copy.deepcopy(window.conf), copy.deepcopy(window.favorites), store.raw
        window.toggle_favorite("sync")
        self.assert_refused(store, window, previous, favorites, expected_bytes=raw)

    def test_change_at_existing_lock_admission_refuses_without_overwrite(self):
        _, store, window = _harness(language="cs")
        previous, favorites = copy.deepcopy(window.conf), copy.deepcopy(window.favorites)
        store.enter_lock = _change_theme
        window.toggle_favorite("sync")
        self.assert_refused(store, window, previous, favorites)
        self.assertEqual(json.loads(store.raw)["theme"], "dark")
        self.assertIn("Načtěte", window.errors[0])

    def test_change_after_cas_initial_read_is_caught_by_final_existing_fence(self):
        _, store, window = _harness()
        previous, favorites = copy.deepcopy(window.conf), copy.deepcopy(window.favorites)
        store.before_read = lambda state: _change_theme(state) if state.reads == 3 else None
        window.toggle_favorite("sync")
        self.assert_refused(store, window, previous, favorites)
        self.assertEqual(json.loads(store.raw)["theme"], "dark")

    def test_same_instance_toggle_add_remove_persists_exact_session_identity(self):
        settings, store, window = _harness()
        window.toggle_favorite("sync")
        self.assertEqual(store.writes, 1)
        self.assertEqual(window.favorites["sync"], {"sync-exact"})
        self.assertEqual(settings.load_settings(store.path).values, window.conf)
        self.assertEqual(window.conf["session_prefs"]["other"]["note"], "retain")
        self.assertFalse(window.conf["session_prefs"]["other"]["notifications"])
        self.assertEqual(window.snapshot.sync[0]["name"], "  A synthetic session  ")
        self.assertEqual(window.refreshes, ["fill", "filter", "detail"])
        window.toggle_favorite("forward")
        self.assertEqual(window.favorites, {"sync": {"sync-exact"}, "forward": {"forward-exact"}})
        window.toggle_favorite("sync")
        self.assertEqual(store.writes, 3)
        self.assertEqual(window.favorites, {"sync": set(), "forward": {"forward-exact"}})
        self.assertEqual(settings.load_settings(store.path).values, window.conf)
        self.assertEqual(window.errors, [])

    def test_onboarding_overlay_and_existing_preference_review_stay_compatible(self):
        settings, store, window = _harness(onboarding=True)
        review = window._capture_session_preferences_review("sync", window.snapshot.sync[0])
        self.assertTrue(review.settings["onboarding_completed"])
        window._save_session_preferences_review(review, {
            "note": "current exact preference", "notifications": True,
            "configuration_proposal": {}, "forward_configuration_proposal": {},
        })
        window.toggle_favorite("sync")
        self.assertEqual(store.writes, 2)
        self.assertTrue(window.conf["onboarding_completed"])
        self.assertEqual(settings.load_settings(store.path).values, window.conf)
        self.assertEqual(window.conf["session_prefs"]["sync-exact"]["note"], "current exact preference")

    def test_missing_settings_default_and_demo_favorite_same_instance(self):
        _, store, window = _harness(demo=True, absent=True)
        window.toggle_favorite("sync")
        self.assertEqual(store.writes, 1)
        self.assertEqual(json.loads(store.raw)["favorites"]["sync"], ["sync-exact"])
        self.assertFalse(json.loads(store.raw)["onboarding_completed"])

    def test_ambiguous_or_unknown_existing_fields_are_preserved(self):
        for raw in (b'{"theme":"system","theme":"dark"}', b'{"external":{"keep":true}}'):
            with self.subTest(raw=raw):
                _, store, window = _harness(disk=raw)
                previous, favorites = copy.deepcopy(window.conf), copy.deepcopy(window.favorites)
                window.toggle_favorite("sync")
                self.assert_refused(store, window, previous, favorites, expected_bytes=raw)

    def test_invalid_or_future_schema_remains_unmodified(self):
        for raw in (b'{"schema_version":2,"external":{"keep":true}}', b'{"favorites":{"sync":true}}'):
            with self.subTest(raw=raw):
                _, store, window = _harness(disk=raw)
                previous, favorites = copy.deepcopy(window.conf), copy.deepcopy(window.favorites)
                window.toggle_favorite("sync")
                self.assert_refused(store, window, previous, favorites, expected_bytes=raw)

    def test_unapproved_demo_onboarding_overlay_is_not_a_disk_update(self):
        _, store, window = _harness(onboarding=True, demo=True)
        previous, favorites, raw = copy.deepcopy(window.conf), copy.deepcopy(window.favorites), store.raw
        window.toggle_favorite("sync")
        self.assert_refused(store, window, previous, favorites, expected_bytes=raw)

    def test_stale_visible_favorite_cache_does_not_invert_the_wrong_receipt(self):
        _, store, window = _harness()
        window.favorites["sync"].add("sync-exact") # stale displayed state, disk/memory say unstarred
        previous, favorites, raw = copy.deepcopy(window.conf), copy.deepcopy(window.favorites), store.raw
        window.toggle_favorite("sync")
        self.assert_refused(store, window, previous, favorites, expected_bytes=raw)

    def test_write_failure_or_missing_native_identifier_never_mutates_ui(self):
        _, store, window = _harness()
        previous, favorites, raw = copy.deepcopy(window.conf), copy.deepcopy(window.favorites), store.raw
        store.fail_write = True
        window.toggle_favorite("sync")
        self.assert_refused(store, window, previous, favorites, expected_bytes=raw)
        store.fail_write = False
        window.errors.clear()
        before_reads = store.reads
        window.snapshot.sync[0]["identifier"] = ""
        window.toggle_favorite("sync")
        self.assertEqual(store.reads, before_reads)
        self.assertEqual(store.writes, 0)
        self.assertEqual(window.conf, previous)
        self.assertEqual(window.favorites, favorites)
        self.assertEqual(window.errors, [])
        self.assertEqual(window.refreshes, [])


if __name__ == "__main__":
    unittest.main()
