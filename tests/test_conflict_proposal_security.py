"""Security-transition policy over opaque ports; no WinAPI emulation or proof."""

import errno
from types import SimpleNamespace

import pytest

from mutaui.services import conflict_recovery_windows as windows
from mutaui.services import conflict_resolver as resolver
from mutaui.services.conflict_recovery_journal import RecoveryJournalError


@pytest.fixture
def security_ports(monkeypatch):
    state = SimpleNamespace(
        values={11: b"target descriptor", 22: b"private descriptor"},
        events=[],
        installed=False,
        fail_set=None,
        fail_flush=None,
        flushes=0,
    )

    def read(handle):
        state.events.append(("read", handle))
        return state.values[handle]

    def write(handle, snapshot):
        assert handle == 22
        state.events.append(("write", snapshot))
        # A setter can fail after changing the ACL, for example at readback.
        state.values[handle] = snapshot
        if snapshot == state.fail_set:
            raise OSError(errno.EIO, "controlled descriptor write/readback failure")

    def flush():
        state.flushes += 1
        state.events.append(("flush", state.flushes))
        if state.flushes == state.fail_flush:
            raise OSError(errno.EIO, "controlled security flush failure")

    monkeypatch.setattr(resolver, "_windows_security_descriptor", read)
    monkeypatch.setattr(resolver, "_windows_set_security_descriptor", write)
    state.scope = lambda snapshot=b"private descriptor": windows._preserve_proposal_security(
        11,
        22,
        snapshot,
        proposal_installed=lambda: state.installed,
        flush_proposal=flush,
    )
    return state


@pytest.mark.parametrize("failure", ["apply", "apply_flush", "install"])
def test_security_transition_restores_private_snapshot_after_any_staged_failure(
    security_ports, failure
):
    state = security_ports
    if failure == "apply":
        state.fail_set = b"target descriptor"
    if failure == "apply_flush":
        state.fail_flush = 1
    with pytest.raises(OSError, match="controlled"), state.scope():
        assert failure == "install"
        assert state.values[22] == b"target descriptor"
        raise OSError(errno.EIO, "controlled install rejection")
    assert state.values[22] == b"private descriptor"
    writes = [value for event, value in state.events if event == "write"]
    assert writes == [b"target descriptor", b"private descriptor"]
    assert state.events[-1][0] == "flush"


def test_security_transition_without_completed_move_restores_even_on_normal_return(security_ports):
    state = security_ports
    with state.scope():
        assert state.values[22] == b"target descriptor"
        assert state.events[-1] == ("flush", 1)
    assert state.values[22] == b"private descriptor"
    assert state.events[-1] == ("flush", 2)


@pytest.mark.parametrize("later_failure", [False, True])
def test_installed_proposal_keeps_target_descriptor_even_if_later_barrier_fails(
    security_ports, later_failure
):
    state = security_ports

    def install():
        with state.scope():
            assert state.values[22] == b"target descriptor"
            state.installed = True
            if later_failure:
                raise OSError(errno.EIO, "controlled post-install barrier failure")

    if later_failure:
        with pytest.raises(OSError, match="post-install"):
            install()
    else:
        install()
    assert state.values[22] == b"target descriptor"
    assert [value for event, value in state.events if event == "write"] == [b"target descriptor"]
    assert state.flushes == 1


def test_security_transition_refuses_changed_private_authority_without_repairing_it(security_ports):
    state = security_ports
    state.values[22] = b"unexpected descriptor"
    with (
        pytest.raises(RecoveryJournalError, match="changed after private preparation"),
        state.scope(),
    ):
        pytest.fail("Changed proposal reached the installation port")
    assert state.values[22] == b"unexpected descriptor"
    assert state.events == [("read", 22)]


def test_unreadable_target_security_never_changes_proposal(security_ports, monkeypatch):
    state = security_ports
    native_read = resolver._windows_security_descriptor

    def read(handle):
        if handle == 11:
            raise OSError(errno.EACCES, "controlled target security refusal")
        return native_read(handle)

    monkeypatch.setattr(resolver, "_windows_security_descriptor", read)
    with pytest.raises(OSError, match="target security"), state.scope():
        pytest.fail("Unreadable target reached the installation port")
    assert state.values[22] == b"private descriptor"
    assert not any(event == "write" for event, _value in state.events)


@pytest.mark.parametrize("failure", ["restore", "restore_flush"])
def test_security_restore_failure_is_reported_without_claiming_success(security_ports, failure):
    state = security_ports
    if failure == "restore":
        state.fail_set = b"private descriptor"
    else:
        state.fail_flush = 2
    with pytest.raises(OSError, match="controlled"), state.scope():
        pass
    assert state.events[-1][0] == ("write" if failure == "restore" else "flush")


def test_unprepared_callers_do_not_change_security_or_acquire_additional_authority(security_ports):
    state = security_ports
    with state.scope(None):
        assert state.events == []
    assert state.values[22] == b"private descriptor"
    assert state.events == []
