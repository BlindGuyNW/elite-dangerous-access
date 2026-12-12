"""Verified fuel burn-rate estimate from consecutive official Status.json Fuel samples.

Read-only: it only consumes Status.json ``Fuel`` values (``FuelMain`` + ``FuelReservoir``)
with their official timestamps and never touches the game. It reports a remaining-time
estimate only when enough real samples show a positive burn; otherwise it reports nothing.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime
import math

from .i18n import pick, t

MIN_WINDOW_S = 30.0    # Need at least this much official time between samples.
MAX_WINDOW_S = 180.0   # Only the recent burn rate matters.
MIN_BURN_T = 0.003     # Ignore rounding noise below this many tons consumed.


class FuelBurnEstimator:
    def __init__(self) -> None:
        self._samples: deque[tuple[float, float]] = deque()

    def reset(self) -> None:
        self._samples.clear()

    def observe(self, timestamp: datetime | None, fuel_main, fuel_reservoir, *, docked: bool = False) -> None:
        if docked or timestamp is None:
            self.reset()
            return
        try:
            total = float(fuel_main) + float(fuel_reservoir)
        except (TypeError, ValueError):
            return
        if not math.isfinite(total) or total < 0:
            return
        ts = timestamp.timestamp()
        if self._samples:
            last_ts, last_total = self._samples[-1]
            if ts <= last_ts:
                return
            if total > last_total + 0.01:
                # Refuel / scoop / reservoir refill from a bigger tank: start a new window.
                self.reset()
        self._samples.append((ts, total))
        while self._samples and ts - self._samples[0][0] > MAX_WINDOW_S:
            self._samples.popleft()

    def minutes_remaining(self) -> float | None:
        if len(self._samples) < 2:
            return None
        first_ts, first_total = self._samples[0]
        last_ts, last_total = self._samples[-1]
        dt = last_ts - first_ts
        burned = first_total - last_total
        if dt < MIN_WINDOW_S or burned < MIN_BURN_T:
            return None
        rate_per_s = burned / dt
        return (last_total / rate_per_s) / 60.0


def format_fuel_runtime(minutes: float | None) -> str:
    """Concise ', about N min left' suffix; empty when no reliable estimate exists."""
    if minutes is None or not math.isfinite(minutes) or minutes < 0:
        return ''
    if minutes < 1.0:
        return pick(', 1분 미만 남음', ', under 1 min left')
    if minutes >= 120.0:
        return t(', 약 {h}시간 남음', ', about {h} h left', h=round(minutes / 60.0))
    return t(', 약 {m}분 남음', ', about {m} min left', m=round(minutes))
