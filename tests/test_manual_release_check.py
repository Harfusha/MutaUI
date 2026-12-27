"""One explicit release check does not change the recurring startup preference."""

from __future__ import annotations

import ast
import inspect
import textwrap
from unittest import TestCase
from unittest.mock import patch

from mutaui.services.update_checker import UpdateCheckResult
from mutaui.ui.controllers import onboarding_controller as onboarding
from mutaui.ui.controllers.pages_controller import PagesMixin
from mutaui.ui.preferences import translate_text


class _Signal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, value):
        for callback in self.callbacks:
            callback(value)


class _Control:
    def __init__(self, text="", callback=None):
        self.text = text
        self.callback = callback
        self.checked = False
        self.enabled = True
        self.visible = True
        self.toggled = _Signal()

    def setChecked(self, value):
        self.checked = bool(value)
        self.toggled.emit(self.checked)

    def isChecked(self):
        return self.checked

    def setEnabled(self, value):
        self.enabled = bool(value)

    def setVisible(self, value):
        self.visible = bool(value)

    def setToolTip(self, _value):
        pass

    def setText(self, value):
        self.text = value

    def click(self):
        if self.enabled and self.callback is not None:
            self.callback()


class _Layout:
    def __init__(self):
        self.widgets = []

    def addWidget(self, widget):
        self.widgets.append(widget)

    def addLayout(self, layout):
        self.widgets.append(layout)


def _build_release_controls(harness):
    # Execute the actual release-control construction from the ordinary Alerts
    # page, with only widget factories replaced (no entire application startup).
    method = ast.parse(textwrap.dedent(inspect.getsource(PagesMixin.alerts_page))).body[0]
    start = next(
        i for i, node in enumerate(method.body)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Attribute)
                and target.attr == "check_updates_on_startup" for target in node.targets)
    )
    end = next(
        i for i in range(start, len(method.body))
        if isinstance(method.body[i], ast.Expr)
        and isinstance(method.body[i].value, ast.Call)
        and isinstance(method.body[i].value.func, ast.Attribute)
        and method.body[i].value.func.attr == "addWidget"
        and isinstance(method.body[i].value.func.value, ast.Name)
        and method.body[i].value.func.value.id == "outer"
    )
    layout = _Layout()
    env = {
        "self": harness, "ul": layout,
        "label": lambda text, **_kwargs: _Control(text),
        "localized_checkbox": _Control,
        "setting_tooltip": lambda *_args: "",
        "FlowLayout": _Layout,
        "button": _Control,
    }
    exec(compile(ast.Module(body=method.body[start - 1:end], type_ignores=[]),
                 "release controls", "exec"), env)
    return layout.widgets[0].text


class _Harness(onboarding.OnboardingMixin):
    def __init__(self, *, startup=False, demo=False, completed=True):
        self.conf = {"check_updates_on_startup": startup,
                     "onboarding_completed": completed}
        self.demo = demo
        self.ui_language = "en"
        self._release_check_running = False
        self._release_check_result = None
        self._release_check_error = False
        self.jobs = []
        self.hint = _build_release_controls(self)

    def submit(self, run, succeeded, failed, finished):
        self.jobs.append((run, succeeded, failed, finished))


class ManualReleaseCheckTests(TestCase):
    def test_explicit_manual_check_with_startup_disabled(self):
        harness = _Harness()
        self.assertFalse(harness.check_updates_on_startup.isChecked())
        self.assertTrue(harness.update_check_button.enabled)
        harness.update_check_button.click()
        self.assertEqual(len(harness.jobs), 1)
        self.assertFalse(harness.update_check_button.enabled)
        self.assertFalse(harness.conf["check_updates_on_startup"])
        result = UpdateCheckResult(
            "99.0.0", True, "https://github.com/Harfusha/MutaUI/releases/tag/v99.0.0"
        )
        run, success, _, finish = harness.jobs.pop()
        with patch.object(onboarding, "check_for_update", return_value=result) as fake:
            success(run())
        fake.assert_called_once_with(current_version=onboarding.APP_VERSION, enabled=True)
        finish()
        self.assertTrue(harness.update_check_button.enabled)
        self.assertFalse(harness.check_updates_on_startup.isChecked())
        self.assertFalse(harness.conf["check_updates_on_startup"])

    def test_startup_uses_persisted_preference_not_unsaved_checkbox(self):
        harness = _Harness()
        harness.check_updates_on_startup.setChecked(True)
        harness.check_for_release_update_on_startup()
        harness.check_for_release_update(startup=True)
        self.assertEqual(harness.jobs, [])
        self.assertFalse(harness.conf["check_updates_on_startup"])
        enabled = _Harness(startup=True)
        enabled.check_updates_on_startup.setChecked(False)
        enabled.check_for_release_update_on_startup()
        self.assertEqual(len(enabled.jobs), 1)
        incomplete = _Harness(startup=True, completed=False)
        incomplete.check_for_release_update_on_startup()
        self.assertEqual(incomplete.jobs, [])

    def test_pending_manual_intent_not_reenabled_by_startup_checkbox(self):
        harness = _Harness(startup=True)
        harness.update_check_button.click()
        self.assertEqual(len(harness.jobs), 1)
        harness.check_updates_on_startup.setChecked(False)
        harness.check_updates_on_startup.setChecked(True)
        self.assertFalse(harness.update_check_button.enabled)
        harness.update_check_button.click()
        harness.check_for_release_update()
        self.assertEqual(len(harness.jobs), 1)

    def test_failure_allows_explicit_retry_without_startup_opt_in(self):
        harness = _Harness()
        harness.update_check_button.click()
        self.assertEqual(len(harness.jobs), 1)
        _, _, fail, finish = harness.jobs.pop()
        fail("synthetic transport failure")
        finish()
        self.assertTrue(harness.update_check_button.enabled)
        self.assertIn("Release check failed", harness.update_status_label.text)
        harness.update_check_button.click()
        self.assertEqual(len(harness.jobs), 1)
        self.assertFalse(harness.conf["check_updates_on_startup"])

    def test_demo_cannot_dispatch_manual_or_startup_check(self):
        harness = _Harness(startup=True, demo=True)
        self.assertFalse(harness.update_check_button.enabled)
        harness.update_check_button.click()
        harness.check_for_release_update()
        harness.check_for_release_update_on_startup()
        self.assertEqual(harness.jobs, [])

    def test_copy_distinguishes_one_time_from_recurring_and_is_localized(self):
        harness = _Harness()
        self.assertIn("without changing the startup preference", harness.hint)
        self.assertIn("never downloaded or installed", harness.hint)
        czech = translate_text(harness.hint, "cs")
        self.assertIn("Jednorázová kontrola nemění předvolbu spuštění", czech)
        self.assertIn("nestahují ani neinstalují", czech)
