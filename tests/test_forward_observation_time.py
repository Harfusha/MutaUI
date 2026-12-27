"""Forwarding rates belong to the observed CLI counters, not GUI delivery time."""

from __future__ import annotations

from types import SimpleNamespace

from mutaui.adapters.mutagen_client import Snapshot
from mutaui.services.monitoring import ForwardTrafficMeter
from mutaui.ui.controllers import snapshot_controller as controller


def session(outbound, inbound=500):
    return {"identifier": "synthetic-forward", "totalOutboundData": outbound, "totalInboundData": inbound}


class Harness(controller.SnapshotLifecycleMixin):
    def __init__(self):
        self.demo = False
        self.client = SimpleNamespace(binary="synthetic-cli")
        self.poll_backoff = SimpleNamespace(can_retry=lambda _force: True)
        self.pending_poll = False
        self.pending_action = False
        self._refresh_again = False
        self._refresh_generation = 0
        self._version_cache = ("", 0.0, "")
        self.traffic_meter = ForwardTrafficMeter()
        self.traffic_rates = (None, None)
        self._traffic_sample_pending = False
        self.jobs = []
        self.applied = []

    def submit(self, work, on_result, on_error, on_done):
        self.jobs.append((work, on_result, on_done))

    def apply_snapshot(self, snapshot, *, generation=None):
        self.applied.append(snapshot)
        controller._apply_forward_traffic(self, snapshot)

    def _complete_pending_launch_requests(self):
        pass


def test_worker_stamp_excludes_optional_version_probe_and_queue_delivery(monkeypatch):
    clock = [8.0]
    clock_calls = []
    calls = []
    counter = [1000]
    duration = [1.0]
    version_delay = [9.0]

    def monotonic():
        clock_calls.append(clock[0])
        return clock[0]

    class Client:
        def __init__(self, binary, **_kwargs):
            self.binary = binary

        def list_sessions_checked(self, kind):
            calls.append(kind)
            clock[0] += duration[0]
            rows = [] if kind == "sync" else [session(counter[0])]
            return SimpleNamespace(sessions=rows, incomplete=False, rejected_count=0)

        def get_version(self):
            calls.append("version")
            clock[0] += version_delay[0]
            return "Mutagen version 0.18.1"

    monkeypatch.setattr(controller.time, "monotonic", monotonic)
    monkeypatch.setattr(controller, "MutagenClient", Client)
    monkeypatch.setattr(controller, "read_registration", lambda _binary: ("registered", ""))
    host = Harness()

    host.refresh(force=True)
    work, publish, done = host.jobs[-1]
    before = len(clock_calls)
    first = work()
    assert len(clock_calls) - before == 4, "reuse the existing per-list timing readings"
    assert first.forward_observed_monotonic == 10.0
    assert first.command_durations["forward list"] == 1.0
    assert clock[0] == 19.0
    publish(first)
    done()
    assert host.traffic_rates == (None, None)
    host._version_cache = (first.version, clock[0], first.binary)

    duration[0] = 0.5
    counter[0] = 2000
    host.refresh(force=True)
    work, publish, done = host.jobs[-1]
    before = len(clock_calls)
    second = work()
    assert len(clock_calls) - before == 4
    assert second.forward_observed_monotonic == 20.0
    assert second.command_durations["forward list"] == 0.5
    assert clock[0] == 20.0
    # Deliver one second after the previous snapshot, although the counter
    # observation interval was ten seconds. No GUI-clock read is needed.
    before = len(clock_calls)
    publish(second)
    done()
    assert len(clock_calls) == before
    assert host.traffic_rates == (100.0, 0.0)
    assert host._traffic_sample_pending
    assert calls == ["sync", "forward", "version", "sync", "forward"]

    # A queue stall after the observation is equally irrelevant.
    duration[0] = 5.0
    counter[0] = 3000
    host.refresh(force=True)
    work, publish, done = host.jobs[-1]
    third = work()
    assert third.forward_observed_monotonic == 30.0
    clock[0] = 50.0
    publish(third)
    done()
    assert host.traffic_rates == (100.0, 0.0)


def test_missing_invalid_or_rebound_observation_resets_rate_baseline():
    host = Harness()

    def apply(stamp, counter, *, binary="synthetic-cli", status="fresh"):
        snap = Snapshot(binary=binary, daemon=True, forward_status=status, forward=[session(counter)],
            forward_observed_monotonic=stamp)
        controller._apply_forward_traffic(host, snap)
        return host.traffic_rates

    assert apply(1.0, 1000) == (None, None)
    assert apply(2.0, 1100) == (100.0, 0.0)
    assert apply(2.0, 1200) == (None, None), "zero observed interval is not a GUI-time delta"

    for bad in (None, float("nan"), float("inf"), True, "2"):
        assert apply(bad, 1300) == (None, None)
        assert not host._traffic_sample_pending
        assert host.traffic_meter.previous == {}
        assert apply(3.0, 1400) == (None, None)
        assert apply(4.0, 1450) == (50.0, 0.0)
    assert apply(5.0, 1500, status="incomplete") == (None, None)
    assert not host._traffic_sample_pending

    assert apply(6.0, 1600) == (None, None)
    assert apply(7.0, 1700) == (100.0, 0.0)
    # A pending old poll is invalidated on selection A -> B -> A before it
    # can deliver. The first new A observation must establish a new baseline.
    host.client.binary = "other-synthetic-cli"
    host.pending_poll = True
    host.refresh(force=True)
    assert host.traffic_meter.previous == {}
    assert not host._traffic_sample_pending
    assert host.traffic_rates == (None, None)
    host.client.binary = "synthetic-cli"
    assert apply(8.0, 1800) == (None, None)
    assert apply(9.0, 1900) == (100.0, 0.0)
    assert apply(10.0, 2000, binary="foreign-cli") == (None, None)
    assert host.traffic_meter.previous == {}
    assert apply(11.0, 2100) == (None, None)


def test_demo_and_actual_empty_membership_and_missing_direction_semantics_remain():
    host = Harness()
    host.demo = True
    host.traffic_rates = (25.0, 10.0)
    controller._apply_forward_traffic(host, Snapshot())
    assert host.traffic_rates == (25.0, 10.0)

    host.demo = False
    def apply(stamp, rows):
        controller._apply_forward_traffic(host, Snapshot(
            binary=host.client.binary, daemon=True, forward_status="fresh",
            forward=rows, forward_observed_monotonic=stamp,
        ))
        return host.traffic_rates

    assert apply(1.0, []) == (0.0, 0.0)
    assert apply(2.0, [session(100, None)]) == (None, None)
    assert apply(3.0, [session(110, None)]) == (10.0, None)
    assert apply(4.0, [session(120, 50)]) == (10.0, None)
    assert apply(5.0, [session(130, 60)]) == (10.0, 10.0)
    assert apply(6.0, []) == (None, None)
    assert apply(7.0, []) == (0.0, 0.0)
