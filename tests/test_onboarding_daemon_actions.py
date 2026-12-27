"""Offline daemon-page availability and worker-ownership regressions."""

import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from mutaui.services.action_planner import ActionPlanner
from mutaui.ui.controllers import onboarding_controller as controller
from mutaui.ui.preferences import active_language, set_active_language, translate_text


class _Host(QWidget, controller.OnboardingMixin):
    def __init__(self, binary: str = ""):
        super().__init__()
        self.ui_language = active_language()
        self.conf = {}
        self.action_planner = ActionPlanner(now=time.monotonic)
        self.client = SimpleNamespace(binary=binary, action_planner=self.action_planner)
        self.pending_action = False
        self.submissions = []

    def _refresh_command_controls(self):
        pass

    def submit(self, work, on_result, on_error=None, on_done=None):
        # Only record callbacks. No CLI, daemon or synthetic command is executed.
        self.submissions.append((work, on_result, on_error, on_done))


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def make_host(qapp, monkeypatch):
    app = qapp
    previous = active_language()
    hosts = []
    monkeypatch.setattr(
        controller, "run_isolated_local_sync_test",
        lambda *_args: pytest.fail("No real local test should run"),
    )

    def make(binary="", language="en"):
        set_active_language(language)
        host = _Host(binary)
        hosts.append(host)
        host.open_onboarding()
        wizard = host.onboarding_wizard
        wizard.next()
        wizard.next()
        app.processEvents()
        return host

    yield make
    for host in hosts:
        if host.onboarding_wizard is not None and controller.isValid(host.onboarding_wizard):
            host.onboarding_wizard.reject()
        host.close()
    set_active_language(previous)
    app.processEvents()


def _daemon_buttons(host):
    wizard = host.onboarding_wizard
    buttons = wizard.currentPage().findChildren(QPushButton)
    local = next(
        button for button in buttons
        if button.text() == translate_text("Run isolated local-only sync test", host.ui_language)
    )
    start = next(
        button for button in buttons
        if button.text() == translate_text("Start Mutagen daemon", host.ui_language)
    )
    return local, start


def _pick(host, monkeypatch, binary, selected=True):
    monkeypatch.setattr(
        controller.QFileDialog, "getOpenFileName",
        lambda *_args: ("fixture.exe" if selected else "", ""),
    )
    monkeypatch.setattr(
        controller, "MutagenClient",
        lambda *_args, **kwargs: SimpleNamespace(
            binary=binary, action_planner=kwargs["action_planner"]
        ),
    )
    host.choose_onboarding_cli()


@pytest.mark.parametrize("language", ["en", "cs"])
def test_missing_cli_disables_real_daemon_page_actions_until_valid_pick(
    make_host, monkeypatch, language
):
    host = make_host(language=language)
    local, start = _daemon_buttons(host)
    assert not local.isEnabled() and not start.isEnabled()
    assert host.onboarding_test_status.text() == translate_text(
        "Select or install the Mutagen CLI before running the local test.", language
    )
    local.click()
    start.click()
    assert host.submissions == []
    _pick(host, monkeypatch, "", selected=False)
    assert not local.isEnabled() and not start.isEnabled()
    _pick(host, monkeypatch, "")
    assert not local.isEnabled() and not start.isEnabled()
    _pick(host, monkeypatch, "fixture-valid.exe")
    assert local.isEnabled() and start.isEnabled()
    assert host._onboarding_pending_client.binary == "fixture-valid.exe"
    assert host.onboarding_test_status.text() == translate_text(
        "The local test has not run yet.", language
    )


@pytest.mark.parametrize("error", [False, True])
def test_one_pending_daemon_action_blocks_duplicate_buttons_and_direct_slots(make_host, error):
    host = make_host(binary="fixture.exe")
    local, start = _daemon_buttons(host)
    local.click()
    host.run_onboarding_local_test()
    host.start_onboarding_daemon()
    start.click()
    assert len(host.submissions) == 1
    assert not local.isEnabled() and not start.isEnabled()
    _, result, failure, done = host.submissions[0]
    if error:
        failure("synthetic failure")
        assert "synthetic failure" in host.onboarding_test_status.text()
    else:
        result("synthetic local result")
        assert host.onboarding_test_status.text() == "synthetic local result"
    assert not local.isEnabled() and not start.isEnabled()
    done()
    assert local.isEnabled() and start.isEnabled()
    start.click()
    assert len(host.submissions) == 2
    assert host.pending_action is True


def test_reselected_cli_waits_for_old_terminal_without_applying_old_result(make_host, monkeypatch):
    host = make_host(binary="fixture-a.exe")
    local, start = _daemon_buttons(host)
    local.click()
    _, old_result, _, old_done = host.submissions[0]
    _pick(host, monkeypatch, "fixture-b.exe")
    assert not local.isEnabled() and not start.isEnabled()
    assert "Waiting" in host.onboarding_test_status.text()
    old_result("obsolete old CLI result")
    assert "obsolete" not in host.onboarding_test_status.text()
    old_done()
    assert local.isEnabled() and start.isEnabled()
    assert host.onboarding_test_status.text() == "The local test has not run yet."
    start.click()
    assert len(host.submissions) == 2


def test_reopened_wizard_waits_for_exact_old_daemon_terminal(make_host):
    host = make_host(binary="fixture-a.exe")
    local, _ = _daemon_buttons(host)
    local.click()
    _, old_result, old_failure, old_done = host.submissions[0]
    host.onboarding_wizard.reject()
    host.open_onboarding()
    host.onboarding_wizard.next()
    host.onboarding_wizard.next()
    new_local, new_start = _daemon_buttons(host)
    assert not new_local.isEnabled() and not new_start.isEnabled()
    assert "Waiting" in host.onboarding_test_status.text()
    new_start.click()
    host.start_onboarding_daemon()
    host.run_onboarding_local_test()
    assert len(host.submissions) == 1
    waiting = host.onboarding_test_status.text()
    old_result("obsolete result")
    old_failure("obsolete error")
    assert host.onboarding_test_status.text() == waiting
    old_done()
    assert new_local.isEnabled() and new_start.isEnabled()
    assert host.onboarding_test_status.text() == "The local test has not run yet."

    new_start.click()
    assert len(host.submissions) == 2
    assert not new_local.isEnabled() and not new_start.isEnabled()
    new_status = host.onboarding_test_status.text()
    old_result("obsolete result")
    old_failure("obsolete error")
    old_done()  # A duplicate old terminal cannot release the new exact token.
    assert host.onboarding_test_status.text() == new_status
    assert not new_local.isEnabled() and not new_start.isEnabled()
    _, new_result, _, new_done = host.submissions[1]
    new_result(None)
    new_done()
    assert new_local.isEnabled() and new_start.isEnabled()
    assert host.onboarding_test_status.text() == "Mutagen daemon started successfully."
    assert host.pending_action is False


@pytest.mark.parametrize("language", ["en", "cs"])
def test_terminal_while_closed_releases_gate_for_next_wizard(make_host, language):
    host = make_host(binary="fixture-a.exe", language=language)
    local, _ = _daemon_buttons(host)
    local.click()
    _, _, _, done = host.submissions[0]
    host.onboarding_wizard.reject()
    done()
    assert host._onboarding_daemon_pending is None
    host.open_onboarding()
    host.onboarding_wizard.next()
    host.onboarding_wizard.next()
    new_local, new_start = _daemon_buttons(host)
    assert new_local.isEnabled() and new_start.isEnabled()
    new_start.click()
    assert len(host.submissions) == 2


def test_reopened_wizard_missing_cli_stays_disabled_after_previous_terminal(make_host):
    host = make_host(binary="fixture-a.exe")
    local, _ = _daemon_buttons(host)
    local.click()
    _, _, _, done = host.submissions[0]
    host.onboarding_wizard.reject()
    host.client = SimpleNamespace(binary="")
    host.open_onboarding()
    host.onboarding_wizard.next()
    host.onboarding_wizard.next()
    new_local, new_start = _daemon_buttons(host)
    assert not new_local.isEnabled() and not new_start.isEnabled()
    assert "Waiting" in host.onboarding_test_status.text()
    done()
    assert not new_local.isEnabled() and not new_start.isEnabled()
    assert host.onboarding_test_status.text() == (
        "Select or install the Mutagen CLI before running the local test."
    )


def test_synchronous_submit_failure_releases_action_gate(make_host, monkeypatch):
    host = make_host(binary="fixture.exe")
    local, start = _daemon_buttons(host)

    def fail_submit(*_args, **_kwargs):
        raise RuntimeError("synthetic submit failure")

    monkeypatch.setattr(host, "submit", fail_submit)
    with pytest.raises(RuntimeError, match="synthetic submit failure"):
        host.start_onboarding_daemon()
    assert local.isEnabled() and start.isEnabled()
    assert host.pending_action is False
