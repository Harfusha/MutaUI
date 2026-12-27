"""Small deterministic render/polling primitives independent of Qt.

Separating these from the UI makes performance constraints testable. None of
these helpers generate or interpolate fake measurements.
"""

from __future__ import annotations

import bisect
import math
import time
from collections.abc import Callable, Iterable, Sequence
from typing import cast

type PerformanceRow = tuple[float, float | None, float | None]


def envelope_downsample(
    rows: Iterable[PerformanceRow], max_points: int = 600
) -> list[PerformanceRow]:
    """Return bounded, genuine measurements (never synthetic unknown values)."""
    return envelope_downsample_with_breaks(rows, max_points)[0]


def envelope_downsample_with_breaks(
    rows: Iterable[PerformanceRow], max_points: int = 600
) -> tuple[list[PerformanceRow], list[tuple[bool, bool]]]:
    """Retain observed extrema and mark omitted gaps independently of values.

    A row kept for hover/keyboard inspection must be an actual input row.
    The second result marks a line break before each row, per metric, when
    an omitted sample in that interval was unavailable.
    """
    points = list(rows)
    max_points = max(8, int(max_points))
    if len(points) <= max_points:
        return points, [(False, False)] * len(points)

    columns = min(2, max(0, len(points[0]) - 1))

    def valid(value: object) -> bool:
        return isinstance(value, (int, float)) and math.isfinite(cast(float, value))

    # Cache validity once and allocate only for metrics that actually have
    # observations. An absent second series must not reduce the first's detail.
    validity = {j: bytearray(valid(row[j]) for row in points) for j in range(1, columns + 1)}
    active = [j for j, flags in validity.items() if any(flags)]
    partial = {j for j in active if 0 in validity[j]}
    # Each bucket may keep min/max and one true missing sample per active
    # partly missing metric, plus endpoints. No uniform-sampling fallback.
    capacity = min(max_points - 2, 2 + 2 * len(active) + len(partial))
    bucket_count = max(1, (max_points - 2) // capacity)
    usable = len(points) - 2
    indices = [0]
    for b in range(bucket_count):
        start = 1 + b * usable // bucket_count
        stop = 1 + (b + 1) * usable // bucket_count
        if start >= stop:
            continue
        selected: set[int] = set()
        for j in active:
            flags = validity[j]
            observed = [i for i in range(start, stop) if flags[i]]
            if observed:
                selected.add(min(observed, key=lambda i: cast(float, points[i][j])))
                selected.add(max(observed, key=lambda i: cast(float, points[i][j])))
            if j in partial:
                missing = next((i for i in range(start, stop) if not flags[i]), None)
                if missing is not None:
                    selected.add(missing)
        for index in (start, stop - 1):
            if len(selected) < capacity:
                selected.add(index)
        indices.extend(sorted(selected))
    indices.append(len(points) - 1)

    output = [points[index] for index in indices]
    breaks = [(False, False)]
    for previous, current in zip(indices, indices[1:]):
        gaps = [
            j <= columns and 0 in validity[j][previous + 1 : current]
            for j in (1, 2)
        ]
        breaks.append((gaps[0], gaps[1]))
    return output, breaks

def nearest_time_index(timestamps: Sequence[float], target: float) -> int:
    """Binary-search the nearest sample in O(log n) (for graph tooltips)."""
    if not timestamps:
        return -1
    idx = bisect.bisect_left(timestamps, target)
    if idx <= 0:
        return 0
    if idx >= len(timestamps):
        return len(timestamps) - 1
    return idx if abs(timestamps[idx] - target) < abs(timestamps[idx - 1] - target) else idx - 1


class RefreshGate:
    """Coalesce UI refreshes; forcing bypasses limit, but updates the clock."""

    def __init__(self, min_seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        if min_seconds < 0:
            raise ValueError("Interval must be non-negative")
        self.min_seconds = float(min_seconds)
        self.clock = clock
        self.last = float("-inf")

    def ready(self, force: bool = False) -> bool:
        now = self.clock()
        if force or now < self.last or now - self.last >= self.min_seconds:
            self.last = now
            return True
        return False

    def reset(self) -> None:
        self.last = float("-inf")


class PollBackoff:
    """Limit repeated failing CLI polls; manual refresh always bypasses it.

    A healthy poll returns immediately to the configured timer interval. Failed
    daemon/CLI queries back off exponentially to `maximum` seconds. The clock
    is injected so retry logic can be tested without sleeping.
    """

    def __init__(
        self,
        base: float = 4.0,
        maximum: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if base <= 0 or maximum < base:
            raise ValueError("Invalid polling backoff interval")
        self.base = base
        self.maximum = maximum
        self.clock = clock
        self.failures = 0
        self.retry_at = 0.0

    def observe(self, success: bool) -> None:
        if success:
            self.failures = 0
            self.retry_at = 0.0
        else:
            self.failures += 1
            self.retry_at = self.clock() + min(
                self.maximum, self.base * (2 ** min(20, self.failures - 1))
            )

    def can_retry(self, force: bool = False) -> bool:
        return force or self.clock() >= self.retry_at

    def remaining(self) -> float:
        return max(0.0, self.retry_at - self.clock())
