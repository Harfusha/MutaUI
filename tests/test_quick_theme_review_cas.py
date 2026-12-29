"""Portable quick theme save authority using the actual settings CAS methods."""

from __future__ import annotations

import ast
import copy
import json
import sys
import types
import unittest
from pathlib import Path

import test_session_favorite_review_cas as shared

ROOT = Path(__file__).resolve().parents[1]
MAIN = "src/mutaui/ui/main_window.py"
PREFERENCES = "src/mutaui/ui/preferences.py"
SOURCE = globals().get("MAIN_SOURCE_OVERRIDE")
PREFERENCE_SOURCE = globals().get("PREFERENCE_SOURCE_OVERRIDE")
if SOURCE is None:
    SOURCE = (ROOT / MAIN).read_text(encoding="utf-8")
if PREFERENCE_SOURCE is None:
    PREFERENCE_SOURCE = (ROOT / PREFERENCES).read_text(encoding="utf-8")


class ThemeInput:
    def __init__(self, value):
        self.data = value

    def findData(self, value):
        return ("system", "dark", "light").index(value)

    def setCurrentIndex(self, index):
        self.data = ("system", "dark", "light")[index]


def _harness(*, displayed="dark", draft="system", system_is_light=False, **kwargs):
    settings, store, window = shared._harness(**kwargs)
    session_controller = sys.modules["_favorite_test_controller"]
    scope = {
        "settings_path": lambda: store.path,
        "_load_reviewed_session_settings": session_controller._load_reviewed_session_settings,
        "write_settings": lambda data: settings.write_settings(store.path, data),
        "write_settings_if_unchanged": settings.write_settings_if_unchanged,
        "ConcurrentSettingsChange": settings.ConcurrentSettingsChange,
        "translate": lambda value, _lang: value,
        "QGuiApplication": types.SimpleNamespace(
            styleHints=lambda: types.SimpleNamespace(colorScheme=lambda: system_is_light)
        ),
        "Qt": types.SimpleNamespace(ColorScheme=types.SimpleNamespace(Light=True)),
    }
    shared._selected(PREFERENCE_SOURCE, scope, {"resolve_theme"})
    node = next(part for part in ast.walk(ast.parse(SOURCE))
                if isinstance(part, ast.FunctionDef) and part.name == "toggle_theme_quick")
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<actual quick theme>", "exec"), scope)
    window.toggle_theme_quick = types.MethodType(scope["toggle_theme_quick"], window)
    window.ui_language = kwargs.get("language", "en")
    window.theme_input = ThemeInput(draft)
    window.displayed = displayed
    events = []
    window.property = lambda name: window.displayed if name == "mutauiResolvedTheme" else None

    def apply_theme(value):
        events.append(("theme", value))
        window.displayed = value

    window.apply_theme = apply_theme
    window._update_theme_toggle_icon = lambda: events.append(("icon", None))
    window.statusBar = lambda: types.SimpleNamespace(
        showMessage=lambda value, duration: events.append(("status", value, duration))
    )
    return settings, store, window, events


def _external_edit(store):
    data = json.loads(store.raw)
    data["favorites"] = {"sync": ["external-favorite"], "forward": []}
    data["session_prefs"] = {"other": {"note": "newer note", "notifications": False}}
    store.raw = json.dumps(data).encode()


class QuickThemeReviewTests(unittest.TestCase):
    def assert_refused(self, store, window, events, original, *, raw=None):
        self.assertEqual(store.writes, 0)
        if raw is not None:
            self.assertEqual(store.raw, raw)
        self.assertEqual(window.conf, original)
        self.assertEqual(window.displayed, "light")
        self.assertEqual(window.theme_input.data, "system")
        self.assertEqual(events, [])
        self.assertEqual(len(window.errors), 1)

    def test_external_favorite_and_note_not_overwritten(self):
        _, store, window, events = _harness(displayed="light")
        original = copy.deepcopy(window.conf)
        _external_edit(store)
        raw = store.raw
        window.toggle_theme_quick()
        self.assert_refused(store, window, events, original, raw=raw)
        self.assertIn("theme was not saved", window.errors[0])

    def test_stale_review_at_lock_or_final_read_keeps_visible_theme_and_draft(self):
        for when in ("lock", "final-read"):
            with self.subTest(when=when):
                _, store, window, events = _harness(displayed="light", language="cs")
                original = copy.deepcopy(window.conf)
                if when == "lock":
                    store.enter_lock = _external_edit
                else:
                    store.before_read = lambda state: _external_edit(state) if state.reads == 3 else None
                window.toggle_theme_quick()
                self.assert_refused(store, window, events, original)
                self.assertEqual(
                    json.loads(store.raw)["session_prefs"]["other"]["note"], "newer note"
                )
                self.assertIn("Motiv nebyl uložen", window.errors[0])

    def test_same_semantic_raw_change_during_review_is_not_overwritten(self):
        _, store, window, events = _harness(displayed="light")
        original = copy.deepcopy(window.conf)
        expected = store.raw + b"\n"
        store.enter_lock = lambda state: setattr(state, "raw", expected)
        window.toggle_theme_quick()
        self.assert_refused(store, window, events, original, raw=expected)

    def test_live_display_not_saved_draft_drives_successful_flip(self):
        for displayed, draft, expected in (("dark", "dark", "light"),
                                            ("light", "system", "dark")):
            with self.subTest(displayed=displayed, draft=draft):
                settings, store, window, events = _harness(displayed=displayed, draft=draft)
                window.toggle_theme_quick()
                self.assertEqual(store.writes, 1)
                self.assertEqual(settings.load_settings(store.path).values, window.conf)
                self.assertEqual(window.conf["theme"], expected)
                self.assertEqual(window.displayed, expected)
                self.assertEqual(window.theme_input.data, expected)
                self.assertEqual(events[:2], [("theme", expected), ("icon", None)])
                self.assertEqual(events[2][0], "status")
                self.assertFalse(window.errors)

    def test_system_theme_resolution_uses_current_preference_and_platform(self):
        for system_is_light, expected in ((True, "dark"), (False, "light")):
            with self.subTest(system_is_light=system_is_light):
                disk = json.dumps({"theme": "system"}).encode()
                _, store, window, _ = _harness(
                    disk=disk, displayed=None, system_is_light=system_is_light
                )
                window.toggle_theme_quick()
                self.assertEqual(store.writes, 1)
                self.assertEqual(window.conf["theme"], expected)
                self.assertEqual(window.displayed, expected)
                self.assertEqual(window.theme_input.data, expected)

    def test_same_instance_favorite_then_theme_keeps_edits(self):
        settings, store, window, _ = _harness()
        window.toggle_favorite("sync")
        window.toggle_theme_quick()
        self.assertEqual(store.writes, 2)
        self.assertEqual(settings.load_settings(store.path).values, window.conf)
        self.assertEqual(window.conf["favorites"]["sync"], ["sync-exact"])
        self.assertEqual(window.conf["session_prefs"]["other"]["note"], "retain")
        self.assertEqual(window.favorites["sync"], {"sync-exact"})
        self.assertEqual(window.errors, [])

    def test_onboarding_known_overlay_and_demo_absence_preserved(self):
        settings, store, window, _ = _harness(onboarding=True)
        window.toggle_theme_quick()
        self.assertEqual(store.writes, 1)
        self.assertTrue(window.conf["onboarding_completed"])
        self.assertEqual(settings.load_settings(store.path).values, window.conf)
        _, store, window, _ = _harness(demo=True, absent=True)
        del window.theme_input
        window.toggle_theme_quick()
        self.assertEqual(store.writes, 1)
        self.assertFalse(window.conf["onboarding_completed"])
        self.assertEqual(window.displayed, "light")

    def test_unrecognized_or_ambiguous_settings_preserved(self):
        for raw in (b'{"theme":"dark","theme":"light"}',
                    b'{"theme":"dark","unknown_future_field":true}',
                    b'{"schema_version":999,"theme":"dark"}'):
            with self.subTest(raw=raw):
                _, store, window, events = _harness(displayed="light")
                original = copy.deepcopy(window.conf)
                store.raw = raw
                window.toggle_theme_quick()
                self.assert_refused(store, window, events, original, raw=raw)

    def test_write_failure_does_not_change_live_display_or_draft(self):
        _, store, window, events = _harness(displayed="light")
        original, raw = copy.deepcopy(window.conf), store.raw
        store.fail_write = True
        window.toggle_theme_quick()
        self.assert_refused(store, window, events, original, raw=raw)
        self.assertEqual(window.errors, ["synthetic disk full"])


if __name__ == "__main__":
    unittest.main()
