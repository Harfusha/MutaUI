"""Onboarding CLI checks use only the selected, synthetic client in these tests."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from mutaui.adapters.mutagen_client import MutagenError
from mutaui.ui import onboarding
from mutaui.ui.controllers import onboarding_controller as controller


class FakeClient:
    def __init__(self, binary="synthetic-A", *, action_planner=None):
        self.binary = binary
        self.action_planner = action_planner
        self.commands = []
        self.failure = None

    def command(self, args, *, timeout, readonly):
        self.commands.append((tuple(args), timeout, readonly))
        if self.failure:
            raise self.failure
        return f"version-{self.binary}"


class Host(QWidget, controller.OnboardingMixin):
    def __init__(self):
        super().__init__()
        self.client = FakeClient()
        self.conf = {}
        self.ui_language = "en"
        self.action_planner = object()
        self.tasks = []
        self._shutdown_pending = False

    def submit(self, work, on_result=None, on_error=None, on_done=None):
        self.tasks.append((work, on_result, on_error, on_done))

    def deliver(self, index):
        work, result, error, done = self.tasks[index]
        try:
            try:
                payload = work()
            except Exception as exc:
                error(str(exc))
            else:
                result(payload)
        finally:
            if done is not None:
                done()


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def host(qapp, monkeypatch):
    # No CLI binary, file inspection, daemon or subprocess in the tests.
    monkeypatch.setattr(onboarding, "detect_binary_architectures", lambda _path: ("x86_64",))
    monkeypatch.setattr(controller, "MutagenClient", FakeClient)
    instance = Host()
    instance.open_onboarding()
    instance.onboarding_wizard.next()
    try:
        yield instance
    finally:
        if instance.onboarding_wizard is not None:
            instance.onboarding_wizard.reject()
            instance.onboarding_wizard.deleteLater()
        instance.deleteLater()
        qapp.processEvents()


def select(host, monkeypatch, binary):
    monkeypatch.setattr(controller.QFileDialog, "getOpenFileName", lambda *_args: (binary, ""))
    host.choose_onboarding_cli()


def expected_commands():
    return [
        (("version",), 5, True),
        (("sync", "create", "--help"), 5, True),
        (("forward", "create", "--help"), 5, True),
    ]


def test_repeated_click_and_direct_call_share_one_pending_check(host):
    button = host.onboarding_cli_check_button
    for _ in range(12):
        button.click()
        host.check_onboarding_cli()
    assert not button.isEnabled()
    assert len(host.tasks) == 1
    host.deliver(0)
    assert host.client.commands == expected_commands()
    assert "version-synthetic-A" in host.onboarding_cli_status.text()
    assert button.isEnabled()
    button.click()
    assert len(host.tasks) == 2  # Explicit fresh check after completion.
    host.deliver(1)
    assert host.client.commands == expected_commands() * 2


def test_normal_cli_error_and_unexpected_worker_error_allow_explicit_retry(host):
    button = host.onboarding_cli_check_button
    host.client.failure = MutagenError("synthetic version failure")
    button.click()
    host.deliver(0)
    assert "synthetic version failure" in host.onboarding_cli_status.text()
    assert button.isEnabled()
    assert host.client.commands == expected_commands()[:1]
    host.client.failure = RuntimeError("synthetic worker failure")
    button.click()
    host.deliver(1)
    assert "synthetic worker failure" in host.onboarding_cli_status.text()
    assert button.isEnabled()
    host.client.failure = None
    button.click()
    host.deliver(2)
    assert "version-synthetic-A" in host.onboarding_cli_status.text()
    assert host.client.commands == expected_commands()[:1] * 2 + expected_commands()


def test_selection_change_old_result_never_unlocks_new_selection(host, monkeypatch):
    original = host.client
    host.check_onboarding_cli()
    select(host, monkeypatch, "synthetic-B")
    assert host.onboarding_cli_check_button.isEnabled()
    selected = host._onboarding_pending_client
    host.check_onboarding_cli()
    assert not host.onboarding_cli_check_button.isEnabled()
    checking = host.onboarding_cli_status.text()
    host.deliver(0)
    assert host.onboarding_cli_status.text() == checking
    assert not host.onboarding_cli_check_button.isEnabled()
    host.check_onboarding_cli()
    assert len(host.tasks) == 2
    host.deliver(1)
    assert original.commands == selected.commands == expected_commands()
    assert "version-synthetic-B" in host.onboarding_cli_status.text()
    assert host.onboarding_cli_check_button.isEnabled()


def test_aba_selection_and_out_of_order_completion(host, monkeypatch):
    host.check_onboarding_cli()
    select(host, monkeypatch, "synthetic-B")
    host.check_onboarding_cli()
    select(host, monkeypatch, "synthetic-A")
    host.check_onboarding_cli()
    newest = host._onboarding_pending_client
    host.deliver(2)
    result = host.onboarding_cli_status.text()
    host.deliver(1)
    host.deliver(0)
    assert newest is not host.client
    assert newest.commands == host.client.commands == expected_commands()
    assert "version-synthetic-A" in result
    assert host.onboarding_cli_status.text() == result
    assert host.onboarding_cli_check_button.isEnabled()


def test_cancelled_file_choice_does_not_replace_pending_check(host, monkeypatch):
    host.check_onboarding_cli()
    select(host, monkeypatch, "")
    assert not host.onboarding_cli_check_button.isEnabled()
    host.check_onboarding_cli()
    assert len(host.tasks) == 1
    host.deliver(0)
    assert host.onboarding_cli_check_button.isEnabled()


def test_reopened_wizard_owns_new_check(host):
    host.check_onboarding_cli()
    first = host.onboarding_wizard
    first.reject()
    host.open_onboarding()
    host.onboarding_wizard.next()
    assert host.onboarding_wizard is not first
    assert host.onboarding_cli_check_button.isEnabled()
    host.check_onboarding_cli()
    checking = host.onboarding_cli_status.text()
    host.deliver(0)
    assert host.onboarding_cli_status.text() == checking
    assert not host.onboarding_cli_check_button.isEnabled()
    host.deliver(1)
    assert "version-synthetic-A" in host.onboarding_cli_status.text()
    assert host.onboarding_cli_check_button.isEnabled()


def test_submit_failure_restores_button(host, monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError("synthetic submit failure")

    original = host.submit
    monkeypatch.setattr(host, "submit", fail)
    with pytest.raises(RuntimeError, match="synthetic submit failure"):
        host.check_onboarding_cli()
    assert host.onboarding_cli_check_button.isEnabled()
    monkeypatch.setattr(host, "submit", original)
    host.check_onboarding_cli()
    assert len(host.tasks) == 1
    host.deliver(0)
    assert host.onboarding_cli_check_button.isEnabled()


def test_missing_cli_and_shutdown_do_not_submit(host):
    host.client.binary = ""
    host.check_onboarding_cli()
    assert not host.tasks
    host.client.binary = "synthetic-A"
    host._shutdown_pending = True
    host.check_onboarding_cli()
    assert not host.tasks
