"""Tray must distinguish known disconnection from verified active sessions."""

from types import SimpleNamespace
import unittest

from mutaui.adapters.mutagen_client import classify
from mutaui.services.tray_status import worst_tray_status
from mutaui.ui.tray_status import update_tray_status
from mutaui.ui.preferences import active_language, set_active_language


class _Tray:
    def __init__(self) -> None:
        self.tip = ""
        self.icon = ""

    def setToolTip(self, text: str) -> None:
        self.tip = text

    def setIcon(self, icon: str) -> None:
        self.icon = icon


class TrayDisconnectedTruthfulnessTests(unittest.TestCase):
    def _status(self, states, *, daemon=True, stale=False):
        return worst_tray_status(
            daemon_online=daemon, sessions_stale=stale, states=states
        )

    def test_native_disconnected_sync_and_forward_are_not_healthy(self):
        for kind in ("sync", "forward"):
            for raw in (0, "disconnected"):
                with self.subTest(kind=kind, raw=raw):
                    state, _detail = classify({"status": raw}, kind)
                    self.assertEqual(state, "idle")
                    self.assertEqual(self._status([state]), "disconnected")

    def test_mixed_active_and_disconnected_are_not_all_active(self):
        active, _ = classify({"status": "watching"}, "sync")
        disconnected, _ = classify({"status": 0}, "forward")
        self.assertEqual(self._status([active, disconnected]), "disconnected")

    def test_empty_and_positively_active_are_distinct(self):
        self.assertEqual(self._status([]), "idle")
        self.assertEqual(self._status(["watching", "healthy", "active"]), "healthy")
        self.assertEqual(self._status(["unexpected"]), "unknown")

    def test_existing_attention_pause_busy_precedence_is_preserved(self):
        for states, expected in (
            (["idle", "error"], "issue"),
            (["idle", "paused"], "paused"),
            (["active", "busy", "idle"], "busy"),
        ):
            with self.subTest(states=states):
                self.assertEqual(self._status(states), expected)

    def test_unavailable_or_stale_does_not_claim_disconnection(self):
        self.assertEqual(self._status(["idle"], daemon=False), "offline")
        self.assertEqual(self._status(["idle"], stale=True), "unknown")

    def test_tray_tooltip_and_icon_are_truthful_in_both_languages(self):
        old = active_language()
        try:
            for language, disconnected, empty, active in (
                ("en", "Status: one or more sessions disconnected", "Status: no sessions",
                 "Status: sessions active"),
                ("cs", "Stav: nejméně jedna relace je odpojená", "Stav: bez relací",
                 "Stav: relace aktivní"),
            ):
                set_active_language(language)
                for states, expected_icon, expected_tip in (
                    ({("forward", "fixture"): "idle"}, "disconnected", disconnected),
                    ({}, "idle", empty),
                    ({("sync", "fixture"): "active"}, "healthy", active),
                ):
                    with self.subTest(language=language, states=states):
                        tray = _Tray()
                        update_tray_status(
                            tray, lambda status: status,
                            SimpleNamespace(daemon=True, sessions_stale=False),
                            states,
                        )
                        self.assertEqual((tray.icon, tray.tip), (expected_icon, expected_tip))
        finally:
            set_active_language(old)
