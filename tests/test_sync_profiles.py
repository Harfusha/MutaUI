from types import SimpleNamespace

import pytest

from mutaui.services.sync_profiles import (
    PROFILES,
    AdaptivePolling,
    native_config_text,
    profile_flags,
)


def test_profiles_use_supported_cli_create_flags_only():
    for key in PROFILES:
        flags = profile_flags(key)
        assert all(
            f.startswith(("--watch-mode=", "--watch-polling-interval=", "--scan-mode="))
            for f in flags
        )
    assert profile_flags("eco_poll") == ["--watch-mode=force-poll", "--watch-polling-interval=60"]
    with pytest.raises(ValueError):
        profile_flags("nonexistent")


def test_adaptive_polling_settles_to_idle_and_wakes_after_change():
    ticks = [100.0]
    policy = AdaptivePolling(fast=2, idle=30, quiet_after=90, clock=lambda: ticks[0])
    snap = SimpleNamespace(
        sync=[{"identifier": "s1", "paused": False, "status": 6, "successfulCycles": 1}],
        forward=[], sync_status="fresh", forward_status="fresh", daemon=True,
    )
    policy.observe(snap)
    assert policy.interval(enabled=True, normal=5) == 2
    ticks[0] = 195
    policy.observe(snap)
    assert policy.interval(enabled=True, normal=5) == 30
    snap.sync[0]["successfulCycles"] = 2
    policy.observe(snap)
    assert policy.interval(enabled=True, normal=5) == 2
    assert policy.interval(enabled=True, normal=5, eco=True) >= 15
    assert policy.interval(enabled=False, normal=7) == 7


@pytest.mark.parametrize("status", ["scanning", "staging-alpha", "staging-beta"])
def test_adaptive_polling_keeps_textual_working_states_fast(status):
    policy = AdaptivePolling(clock=lambda: 100.0)
    policy.observe(SimpleNamespace(
        sync=[{"identifier": "s1", "status": status}], forward=[],
        sync_status="fresh", forward_status="fresh", daemon=True,
    ))
    assert policy.busy
    assert policy.interval(enabled=True, normal=20) == 2


def test_session_config_view_does_not_make_up_bandwidth_data():
    txt = native_config_text({"watch": {"mode": 1, "pollingInterval": 20}, "scanMode": 2})
    assert "20" in txt
    assert "Scan mode" in txt



def _snapshot(sync=(), forward=(), *, sync_status="fresh", forward_status="fresh", daemon=True):
    return SimpleNamespace(
        sync=list(sync), forward=list(forward),
        sync_status=sync_status, forward_status=forward_status, daemon=daemon,
    )


def test_stale_cached_busy_does_not_keep_fast_polling_or_change_last_known_signature():
    ticks = [0.0]
    policy = AdaptivePolling(fast=2, idle=30, quiet_after=90, clock=lambda: ticks[0])
    busy = {"identifier": "sync", "status": "scanning"}
    forward = {"identifier": "forward", "status": "forwarding"}
    policy.observe(_snapshot([busy], [forward]))
    signature = policy.previous_signature
    assert policy.busy and policy.interval(enabled=True, normal=5) == 2

    for now in (100.0, 200.0, 300.0):
        ticks[0] = now
        policy.observe(_snapshot([busy], [forward], sync_status="stale"))
        assert not policy.busy
        assert policy.previous_signature == signature
        assert policy.last_activity == 0.0
        assert policy.interval(enabled=True, normal=5) == 30


def test_fresh_other_kind_change_still_wakes_while_stale_signature_is_retained():
    ticks = [0.0]
    policy = AdaptivePolling(fast=2, idle=30, quiet_after=90, clock=lambda: ticks[0])
    sync = {"identifier": "sync", "status": 6, "successfulCycles": 1}
    forward = {"identifier": "forward", "status": 3, "totalConnections": 1}
    policy.observe(_snapshot([sync], [forward]))
    ticks[0] = 100.0
    policy.observe(_snapshot([], [forward], sync_status="unavailable"))
    assert policy.interval(enabled=True, normal=5) == 30
    assert any(item[1] == "sync" for item in policy.previous_signature)

    ticks[0] = 110.0
    policy.observe(_snapshot([], [{**forward, "totalConnections": 2}], sync_status="stale"))
    assert policy.interval(enabled=True, normal=5) == 2
    assert policy.last_activity == 110.0
    assert any(item[1] == "sync" for item in policy.previous_signature)


def test_unavailable_then_same_fresh_is_not_deletion_or_activity_but_fresh_empty_is():
    ticks = [0.0]
    policy = AdaptivePolling(fast=2, idle=30, quiet_after=90, clock=lambda: ticks[0])
    sync = {"identifier": "sync", "status": 6}
    policy.observe(_snapshot([sync]))
    original = policy.previous_signature
    ticks[0] = 100.0
    policy.observe(_snapshot([], sync_status="incomplete"))
    assert policy.previous_signature == original
    assert policy.last_activity == 0.0
    ticks[0] = 110.0
    policy.observe(_snapshot([sync]))
    assert policy.previous_signature == original
    assert policy.last_activity == 0.0
    assert policy.interval(enabled=True, normal=5) == 30

    ticks[0] = 120.0
    policy.observe(_snapshot([]))
    assert policy.previous_signature == ()
    assert policy.last_activity == 120.0
    assert policy.interval(enabled=True, normal=5) == 2


def test_no_fresh_snapshot_neither_invents_initial_activity_nor_retains_current_busy():
    ticks = [0.0]
    policy = AdaptivePolling(fast=2, idle=30, quiet_after=90, clock=lambda: ticks[0])
    busy = {"identifier": "sync", "status": "scanning"}
    policy.observe(_snapshot([busy], sync_status="unknown", forward_status="unavailable"))
    assert not policy.busy and policy.previous_signature is None and policy.last_activity is None
    assert policy.interval(enabled=True, normal=5) == 30

    policy.observe(_snapshot([busy]))
    known = policy.previous_signature
    ticks[0] = 100.0
    policy.observe(_snapshot([busy], sync_status="stale", forward_status="unavailable"))
    assert not policy.busy and policy.previous_signature == known
    assert policy.last_activity == 0.0
    assert policy.interval(enabled=True, normal=5) == 30



def test_stopped_daemon_cannot_supply_current_activity_even_with_inconsistent_status():
    ticks = [0.0]
    policy = AdaptivePolling(fast=2, idle=30, quiet_after=90, clock=lambda: ticks[0])
    busy = {"identifier": "sync", "status": "scanning"}
    policy.observe(_snapshot([busy]))
    original = policy.previous_signature
    ticks[0] = 100.0
    policy.observe(_snapshot([busy], daemon=False))
    assert not policy.busy and policy.previous_signature == original
    assert policy.last_activity == 0.0
    assert policy.interval(enabled=True, normal=5) == 30
