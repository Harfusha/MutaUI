"""Regression coverage for bulk session transition titles and traversal."""

from types import SimpleNamespace

from mutaui.services.session_notification_gate import SessionNotificationGate
from mutaui.ui.session_alerts import check_alerts


class CountingRows(list):
    def __init__(self, rows):
        super().__init__(rows)
        self.visits = 0

    def __iter__(self):
        for row in super().__iter__():
            self.visits += 1
            yield row


def window_for(previous):
    logs, tray_messages = [], []
    window = SimpleNamespace(
        previous_daemon=True,
        previous_states=previous,
        conf={"alerts": True, "session_prefs": {}},
        tray=SimpleNamespace(
            isVisible=lambda: True, showMessage=lambda *args: tray_messages.append(args)
        ),
        session_notification_gate=SessionNotificationGate(debounce_seconds=0),
        add_log=logs.append,
    )
    return window, logs, tray_messages


def row(identifier, name, status):
    return {"identifier": identifier, "name": name, "status": status}


def observe(window, sync, forward=(), *, sync_status="fresh", forward_status="fresh"):
    check_alerts(
        window,
        SimpleNamespace(
            daemon=True,
            sync=sync,
            forward=forward,
            sync_status=sync_status,
            forward_status=forward_status,
        ),
        classify_session=lambda session, _kind: (session["status"], None),
        quiet_hours=lambda *_args, **_kwargs: False,
    )


def test_bulk_pause_titles_need_only_one_group_lookup_pass():
    size = 1000
    rows = CountingRows(row(f"s-{i}", f"Session {i}", "paused") for i in range(size))
    previous = {("sync", f"s-{i}"): "active" for i in range(size)}
    window, logs, desktop = window_for(previous)
    observe(window, rows)
    assert logs == [f"Session Session {i} was paused" for i in range(size)]
    assert not desktop
    assert window.previous_states == {key: "paused" for key in previous}
    assert rows.visits == 4 * size


def test_sparse_change_stops_lookup_as_soon_as_exact_row_found():
    size = 1000
    rows = CountingRows(
        row(f"s-{i}", f"S{i}", "paused" if i == 0 else "active") for i in range(size)
    )
    window, logs, _desktop = window_for({("sync", f"s-{i}"): "active" for i in range(size)})
    observe(window, rows)
    assert logs == ["Session S0 was paused"]
    assert rows.visits == 3 * size + 1
    rows.visits = 0
    observe(window, rows)
    assert rows.visits == 3 * size
    assert logs == ["Session S0 was paused"]


def test_group_identity_first_match_and_notification_order_remain_exact():
    sync = CountingRows([
        row("same", "Sync first", "error"),
        row("same", "Sync duplicate", "error"),
        row(1, "Numeric", "error"),
    ])
    forward = CountingRows([row("same", "Forward", "paused")])
    window, logs, desktop = window_for(
        {("forward", "same"): "active", ("sync", "same"): "active", ("sync", "1"): "active"}
    )
    observe(window, sync, forward)
    assert logs == [
        "WARNING: Session Sync first needs attention",
        "WARNING: Session 1 needs attention",
        "Session Forward was paused",
    ]
    assert len(desktop) == 1
    assert window._last_notification_session_keys == (("sync", "same"), ("sync", "1"))
    # Like the previous gate, the issue title reflects the last observed duplicate;
    # the transition log independently uses the first exact matching row.
    assert window.session_notification_gate._notified == {
        ("sync", "same"): "Sync duplicate", ("sync", "1"): "Numeric"
    }
    assert sync.visits == 12
    assert forward.visits == 4


def test_stale_group_does_not_log_transitions_and_incomplete_retains_previous():
    sync = CountingRows([row("stale", "Stale", "paused")])
    forward = CountingRows([row("fresh", "Fresh", "busy")])
    previous = {("sync", "stale"): "active", ("forward", "fresh"): "error",
                ("forward", "missing"): "error"}
    window, logs, desktop = window_for(previous)
    observe(window, sync, forward, sync_status="stale", forward_status="incomplete")
    assert logs == ["Session Fresh recovery in progress"]
    assert not desktop
    assert window.previous_states == {
        ("sync", "stale"): "active", ("forward", "fresh"): "busy", ("forward", "missing"): "error"
    }
    assert sync.visits == 1
    assert forward.visits == 4
