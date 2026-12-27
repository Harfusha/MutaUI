"""Synthetic modal ownership controls for global YAML conflict review."""

from __future__ import annotations

from contextlib import ExitStack
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mutaui.ui import global_config_editor as editor


COMPARE = "Compare with draft"
MERGE = "Keep draft and merge manually"
RELOAD = "Reload external changes"
CANCEL = "Cancel"


class TextControl:
    def __init__(self, value):
        self.value = value
        self.enabled = True
        self.readonly = False

    def text(self):
        return self.value

    def toPlainText(self):
        return self.value

    def setEnabled(self, enabled):
        self.enabled = enabled

    def setReadOnly(self, readonly):
        self.readonly = readonly


class GlobalYamlConflictOwnershipTest(unittest.TestCase):
    def setUp(self):
        self.original = SimpleNamespace(valid=True, text="original source")
        self.latest = SimpleNamespace(valid=True, text="external source", error=None)
        self.collision = SimpleNamespace(latest=self.latest)
        self.window = SimpleNamespace(
            _global_yaml_tracking_ready=True, _global_yaml_request=4,
            _global_yaml_busy=False, _global_yaml_writing=False,
            _global_config_snapshot=self.original,
            global_config_path_input=TextControl("/synthetic-a.yml"),
            global_config_editor=TextControl("reviewed draft"),
        )
        self.actions = []
        self.dialogs = []
        self.disposals = 0
        self.compared = []
        self.after_compare = None
        self.reloads = []
        self.statuses = []
        self.submissions = []
        owner = self

        class Choice:
            Icon = SimpleNamespace(Warning=1)
            ButtonRole = SimpleNamespace(AcceptRole=1, ActionRole=2, RejectRole=3)

            def __init__(self, _parent):
                self.buttons = {}
                self.selected = None
                owner.dialogs.append(self)

            def setIcon(self, _icon):
                pass

            def setDetailedText(self, _text):
                pass

            def addButton(self, name, _role):
                button = object()
                self.buttons[name] = button
                return button

            def setDefaultButton(self, _button):
                pass

            def exec(self):
                action, callback = owner.actions.pop(0)
                if callback is not None:
                    callback()
                self.selected = self.buttons[action]
                return 0

            def clickedButton(self):
                return self.selected

            def deleteLater(self):
                owner.disposals += 1

        def compare(_parent, external_text, draft_text):
            owner.compared.append((external_text, draft_text))
            if owner.after_compare is not None:
                owner.after_compare()

        def submit(_host, _request, work, on_result, on_error):
            owner.submissions.append((work, on_result, on_error))

        stack = ExitStack()
        self.addCleanup(stack.close)
        for key, value in {
            "QMessageBox": Choice,
            "active_language": lambda: "en",
            "translate_text": lambda text, _language: text,
            "set_localized_title": lambda *_args: None,
            "set_localized_text": lambda *_args: None,
            "show_config_compare_dialog": compare,
            "load_global_config": lambda _host, *, discard_confirmed=False: owner.reloads.append(discard_confirmed),
            "_set_yaml_status": lambda _host, text, *_args: owner.statuses.append(text),
            "_submit_yaml_task": submit,
        }.items():
            stack.enter_context(patch.object(editor, key, value))

    def queue(self, action, callback=None):
        self.actions.append((action, callback))

    def conflict(self):
        editor._handle_yaml_conflict(self.window, self.collision)

    def test_compare_then_cancel_is_inspection_only(self):
        self.queue(COMPARE)
        self.queue(CANCEL)
        self.conflict()
        self.assertEqual(self.compared, [("external source", "reviewed draft")])
        self.assertIs(self.window._global_config_snapshot, self.original)
        self.assertEqual(self.window.global_config_editor.toPlainText(), "reviewed draft")
        self.assertEqual(len(self.dialogs), 2)
        self.assertEqual(self.disposals, 2)
        self.assertEqual(self.actions, [])
        self.assertEqual(self.reloads, [])
        self.assertIn("Your draft was kept", self.statuses[-1])

    def test_compare_then_explicit_merge_rebinds_only_after_second_action(self):
        self.queue(COMPARE)
        self.queue(MERGE, lambda: self.assertIs(self.window._global_config_snapshot, self.original))
        self.conflict()
        self.assertIs(self.window._global_config_snapshot, self.latest)
        self.assertEqual(self.window.global_config_editor.toPlainText(), "reviewed draft")
        self.assertEqual(len(self.dialogs), 2)
        self.assertEqual(self.actions, [])
        self.assertIn("new baseline", self.statuses[-1])

    def test_stale_compare_does_not_open_or_update_current_context(self):
        def changed():
            self.window.global_config_path_input.value = "/synthetic-b.yml"
            self.window.global_config_editor.value = "new draft"
            self.window._global_yaml_request += 1

        self.queue(COMPARE, changed)
        self.conflict()
        self.assertEqual(self.compared, [])
        self.assertIs(self.window._global_config_snapshot, self.original)
        self.assertEqual(self.window.global_config_editor.toPlainText(), "new draft")
        self.assertEqual(self.statuses, [])

    def test_stale_manual_merge_does_not_rebind_current_draft(self):
        def changed():
            self.window.global_config_editor.value = "new draft"
            self.window._global_yaml_request += 1

        self.queue(MERGE, changed)
        self.conflict()
        self.assertIs(self.window._global_config_snapshot, self.original)
        self.assertEqual(self.window.global_config_editor.toPlainText(), "new draft")
        self.assertEqual(self.statuses, [])

    def test_nested_compare_path_aba_is_stale_even_when_text_returns(self):
        def aba():
            self.window.global_config_path_input.value = "/synthetic-b.yml"
            self.window._global_yaml_request += 1
            self.window.global_config_path_input.value = "/synthetic-a.yml"
            self.window._global_yaml_request += 1

        self.queue(COMPARE)
        self.after_compare = aba
        self.conflict()
        self.assertEqual(self.compared, [("external source", "reviewed draft")])
        self.assertIs(self.window._global_config_snapshot, self.original)
        self.assertEqual(len(self.dialogs), 1)
        self.assertEqual(self.statuses, [])

    def test_nested_compare_draft_change_without_generation_still_invalidates(self):
        self.queue(COMPARE)
        self.after_compare = lambda: setattr(self.window.global_config_editor, "value", "new draft")
        self.conflict()
        self.assertIs(self.window._global_config_snapshot, self.original)
        self.assertEqual(self.window.global_config_editor.toPlainText(), "new draft")
        self.assertEqual(self.statuses, [])

    def test_current_reload_and_manual_merge_preserve_explicit_action(self):
        self.queue(RELOAD)
        self.conflict()
        self.assertEqual(self.reloads, [True])
        self.assertIs(self.window._global_config_snapshot, self.original)
        self.queue(MERGE)
        self.conflict()
        self.assertIs(self.window._global_config_snapshot, self.latest)

    def test_invalid_external_compare_is_read_only_and_returns_to_choices(self):
        self.latest.valid = False
        self.latest.error = "synthetic parse error"
        self.queue(COMPARE)
        self.queue(CANCEL)
        self.conflict()
        self.assertEqual(self.compared, [("external source", "reviewed draft")])
        self.assertIs(self.window._global_config_snapshot, self.original)
        self.assertEqual(len(self.dialogs), 2)
        self.assertTrue(all(MERGE not in dialog.buttons for dialog in self.dialogs))

    def test_stale_original_save_callback_never_presents_wrong_file_conflict(self):
        editor._save_yaml_preview(
            self.window, 4, "/synthetic-a.yml", "reviewed draft", object(),
        )
        self.assertEqual(len(self.submissions), 1)
        # Programmatic change while writing: the ordinary input invalidation
        # deliberately suppresses generation changes during this period.
        self.window.global_config_path_input.value = "/synthetic-b.yml"
        self.window.global_config_editor.value = "new draft"
        self.queue(MERGE)
        self.submissions[0][1]((None, None, self.collision, None))
        self.assertEqual(self.dialogs, [])
        self.assertIs(self.window._global_config_snapshot, self.original)
        self.assertEqual(self.window.global_config_editor.toPlainText(), "new draft")
        self.assertFalse(self.window._global_yaml_busy)
        self.assertTrue(self.window.global_config_path_input.enabled)

    def test_current_original_save_callback_still_offers_explicit_merge(self):
        editor._save_yaml_preview(
            self.window, 4, "/synthetic-a.yml", "reviewed draft", object(),
        )
        self.queue(MERGE)
        self.submissions[0][1]((None, None, self.collision, None))
        self.assertEqual(len(self.dialogs), 1)
        self.assertIs(self.window._global_config_snapshot, self.latest)
        self.assertFalse(self.window._global_yaml_busy)


if __name__ == "__main__":
    unittest.main()
