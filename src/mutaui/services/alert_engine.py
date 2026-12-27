"""Sustained resource alerts with one notification per incident."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any


def _number(value: Any) -> float:
    try:
        numeric = float(value)
        return numeric if math.isfinite(numeric) else 0.0
    except (ValueError, TypeError, OverflowError):
        return 0.0


def observed_metric(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        numeric = float(value)
        return numeric if math.isfinite(numeric) and numeric >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


@dataclass(frozen=True)
class ResourceAlert:
    key: str
    message: str
    value: float


class AlertEngine:
    """Sustained threshold alerts with one alert per incident and rearm after recovery.

    Intermittent threshold violations reset the hold timer. The notification only
    fires when the metric stays above the limit for the configured duration.
    """

    def __init__(self) -> None:
        self.started: dict[str, float] = {}
        self.fired: set[str] = set()

    def evaluate(
        self,
        cpu: float | None,
        ram_bytes: float | None,
        *,
        cpu_limit: float = 90.0,
        ram_limit_mb: float = 1024,
        hold_seconds: float = 20,
        enabled_cpu: bool = False,
        enabled_ram: bool = False,
        now: float | None = None,
    ) -> list[ResourceAlert]:
        now = time.monotonic() if now is None else now
        ram = observed_metric(ram_bytes)
        limits = (
            ("cpu", enabled_cpu, observed_metric(cpu), max(1, _number(cpu_limit)), "CPU", "%"),
            (
                "ram",
                enabled_ram,
                ram / 1024**2 if ram is not None else None,
                max(1, _number(ram_limit_mb)),
                "RAM",
                "MB",
            ),
        )
        alerts = []
        for key, enabled, value, threshold, name, unit in limits:
            if enabled and value is None:
                # Missing observations break a pending continuous hold, but
                # cannot prove recovery or re-arm an already fired incident.
                self.started.pop(key, None)
                continue
            if not enabled or value is None or value < threshold:
                self.started.pop(key, None)
                self.fired.discard(key)
                continue
            self.started.setdefault(key, now)
            if key not in self.fired and now - self.started[key] >= max(0, hold_seconds):
                self.fired.add(key)
                alerts.append(
                    ResourceAlert(
                        key,
                        f"Mutagen {name}: {value:.1f} {unit} (limit {threshold:.1f} {unit})",
                        value,
                    )
                )
        return alerts
