"""Portable profile settings save authority: reuse exact favorite CAS fixture."""

from __future__ import annotations

import ast
import copy
import json
import sys
import types
import unittest
from pathlib import Path
from typing import Any

import test_session_favorite_review_cas as shared

SOURCE_PATH = "src/mutaui/ui/controllers/settings_bundle_controller.py"
SOURCE = globals().get("BUNDLE_SOURCE_OVERRIDE")
if SOURCE is None:
    SOURCE = (Path(__file__).resolve().parents[1] / SOURCE_PATH).read_text(encoding="utf-8")


class Control:
    def __init__(self, value):
        self.data = value

    def value(self):
        return self.data

    def currentData(self):
        return self.data

    def isChecked(self):
        return self.data

    def text(self):
        return self.data


def _harness(**kwargs):
    settings, store, window = shared._harness(**kwargs)
    session_controller = sys.modules["_favorite_test_controller"]
    namespace = {
        "Any": Any, "settings_path": lambda: store.path,
        "_load_reviewed_session_settings": session_controller._load_reviewed_session_settings,
        "write_settings": lambda data: settings.write_settings(store.path, data),
        "write_settings_if_unchanged": settings.write_settings_if_unchanged,
        "ConcurrentSettingsChange": settings.ConcurrentSettingsChange,
        "active_language": lambda: kwargs.get("language", "en"),
        "translate_text": lambda value, _lang: value,
    }
    messages, effects, clients = [], [], []

    def make_client(binary, *, action_planner):
        client = types.SimpleNamespace(binary="" if binary == "invalid" else binary,
                                       action_planner=action_planner)
        clients.append(client)
        return client

    namespace["MutagenClient"] = make_client
    namespace["QMessageBox"] = types.SimpleNamespace(
        warning=lambda _window, title, message: messages.append(("warning", title, message)),
        critical=lambda _window, title, message: messages.append(("critical", title, message)),
    )
    # Select the one exact method without importing or initializing Qt.
    tree = ast.parse(SOURCE)
    selected = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                    and node.name == "SettingsBundleMixin")
    selected.body = [node for node in selected.body if isinstance(node, ast.FunctionDef)
                     and node.name == "save_settings"]
    futures = [node for node in tree.body if isinstance(node, ast.ImportFrom)
               and node.module == "__future__"]
    exec(compile(ast.Module(body=futures + [selected], type_ignores=[]),
                 "<actual settings save>", "exec"), namespace)
    window.save_settings = types.MethodType(namespace["SettingsBundleMixin"].save_settings, window)
    window.pending_action = False
    window.action_planner = types.SimpleNamespace(has_active_mutations=lambda: False)
    fields = {
        "binary_edit": "binary", "interval_input": "interval",
        "metric_interval_input": "metric_interval", "eco_tray_input": "eco_tray",
        "tray_input": "tray", "alert_input": "alerts", "adaptive_input": "adaptive_poll",
        "fast_interval_input": "adaptive_fast", "idle_interval_input": "adaptive_idle",
        "quiet_after_input": "adaptive_quiet", "new_sync_profile_input": "new_sync_profile",
        "theme_input": "theme", "language_input": "language",
    }
    for control, field in fields.items():
        setattr(window, control, Control(window.conf[field]))
    window.new_sync_profile_input.data = "eco_poll"
    window.interval_input.data = 9
    window.snapshot.sessions_stale = False
    window.adaptive_policy = types.SimpleNamespace(fast=2, idle=30, quiet_after=90)
    window.poll_backoff = types.SimpleNamespace(base=4, observe=lambda *args: effects.append(("observe", args)))
    window.apply_theme = lambda value: effects.append(("theme", value))
    window.apply_ui_language = lambda value: effects.append(("language", value))
    window.update_polling_mode = lambda: effects.append(("poll", None))
    window._version_cache = ("old", 1.0, "old")
    window.add_log = lambda value: effects.append(("log", value))
    window.refresh = lambda **kwargs: effects.append(("refresh", kwargs))
    return settings, store, window, messages, effects, clients


def _external_edit(store):
    data = json.loads(store.raw)
    data["favorites"] = {"sync": ["external-favorite"], "forward": []}
    data["session_prefs"] = {"other": {"note": "newer external note", "notifications": False}}
    store.raw = json.dumps(data).encode()


class SettingsSaveReviewTests(unittest.TestCase):
    def assert_refused(self, store, window, messages, effects, original, original_client,
                       *, expected_bytes=None):
        self.assertEqual(store.writes, 0)
        if expected_bytes is not None:
            self.assertEqual(store.raw, expected_bytes)
        self.assertEqual(window.conf, original)
        self.assertIs(window.client, original_client)
        self.assertFalse(window.snapshot.sessions_stale)
        self.assertEqual(window.new_sync_profile_input.data, "eco_poll")
        self.assertEqual(window.interval_input.data, 9)
        self.assertEqual(window._version_cache, ("old", 1.0, "old"))
        self.assertEqual(window._table_signatures, {"sync": "old-sync", "dashboard": "old-dashboard"})
        self.assertEqual(effects, [])
        self.assertEqual(len(messages), 1)

    def test_external_favorite_and_session_note_survive_stale_profile_save(self):
        _, store, window, messages, effects, _ = _harness()
        original, client = copy.deepcopy(window.conf), window.client
        _external_edit(store)
        raw = store.raw
        window.save_settings()
        self.assert_refused(store, window, messages, effects, original, client, expected_bytes=raw)
        self.assertIn("draft was not saved", messages[0][2])

    def test_external_change_at_lock_or_final_read_preserves_profile_draft(self):
        for when in ("lock", "final-read"):
            with self.subTest(when=when):
                _, store, window, messages, effects, _ = _harness(language="cs")
                original, client = copy.deepcopy(window.conf), window.client
                if when == "lock":
                    store.enter_lock = _external_edit
                else:
                    store.before_read = lambda state: _external_edit(state) if state.reads == 3 else None
                window.save_settings()
                self.assert_refused(store, window, messages, effects, original, client)
                self.assertEqual(json.loads(store.raw)["session_prefs"]["other"]["note"], "newer external note")
                self.assertIn("Rozpracované hodnoty nebyly uloženy", messages[0][2])

    def test_same_instance_favorite_then_profile_save_keeps_both_user_edits(self):
        settings, store, window, messages, effects, _ = _harness()
        window.toggle_favorite("sync")
        self.assertEqual(store.writes, 1)
        window.save_settings()
        self.assertEqual(store.writes, 2)
        self.assertEqual(settings.load_settings(store.path).values, window.conf)
        self.assertEqual(window.conf["new_sync_profile"], "eco_poll")
        self.assertEqual(window.conf["interval"], 9)
        self.assertEqual(window.conf["favorites"]["sync"], ["sync-exact"])
        self.assertEqual(window.conf["session_prefs"]["other"]["note"], "retain")
        self.assertEqual(window.favorites["sync"], {"sync-exact"})
        self.assertEqual(effects[-1], ("refresh", {"force": True}))
        self.assertEqual(messages, [])

    def test_binary_guard_precedes_any_settings_review_or_write(self):
        for binary, blocked in (("invalid", False), ("other-mutagen", True)):
            with self.subTest(binary=binary):
                _, store, window, messages, effects, _ = _harness()
                original, client, raw = copy.deepcopy(window.conf), window.client, store.raw
                window.binary_edit.data = binary
                window.action_planner.has_active_mutations = lambda: blocked
                window.save_settings()
                self.assert_refused(store, window, messages, effects, original, client, expected_bytes=raw)
                self.assertEqual(store.reads, 0)
                self.assertEqual(window.binary_edit.data, binary)
                self.assertEqual(messages[0][0], "warning")

    def test_accepted_binary_change_updates_client_and_invalidates_old_sessions(self):
        settings, store, window, messages, effects, clients = _harness()
        window.binary_edit.data = "other-mutagen"
        window.save_settings()
        self.assertEqual(store.writes, 1)
        self.assertEqual(settings.load_settings(store.path).values, window.conf)
        self.assertEqual(window.conf["binary"], "other-mutagen")
        self.assertIs(window.client, clients[0])
        self.assertTrue(window.snapshot.sessions_stale)
        self.assertEqual(effects[-1], ("refresh", {"force": True}))
        self.assertEqual(messages, [])

    def test_onboarding_overlay_is_preserved_and_demo_missing_settings_still_work(self):
        for options in ({"onboarding": True}, {"demo": True, "absent": True}):
            with self.subTest(options=options):
                settings, store, window, messages, effects, _ = _harness(**options)
                window.save_settings()
                self.assertEqual(store.writes, 1)
                self.assertEqual(settings.load_settings(store.path).values, window.conf)
                self.assertEqual(window.conf["onboarding_completed"], bool(options.get("onboarding")))
                self.assertEqual(window.conf["new_sync_profile"], "eco_poll")
                self.assertEqual(messages, [])
                self.assertEqual(effects[-1], ("refresh", {"force": True}))

    def test_schema_or_unknown_field_never_overwritten(self):
        for raw in (b'{"schema_version":2}', b'{"external":{"keep":true}}', b'{"theme":"system","theme":"dark"}'):
            with self.subTest(raw=raw):
                _, store, window, messages, effects, _ = _harness(disk=raw)
                original, client = copy.deepcopy(window.conf), window.client
                window.save_settings()
                self.assert_refused(store, window, messages, effects, original, client, expected_bytes=raw)

    def test_write_failure_preserves_draft_and_active_ui_state(self):
        _, store, window, messages, effects, _ = _harness()
        original, client, raw = copy.deepcopy(window.conf), window.client, store.raw
        store.fail_write = True
        window.binary_edit.data = "other-mutagen"
        window.save_settings()
        self.assert_refused(store, window, messages, effects, original, client, expected_bytes=raw)
        self.assertEqual(window.binary_edit.data, "other-mutagen")
        self.assertEqual(messages[0][2], "synthetic disk full")


if __name__ == "__main__":
    unittest.main()
