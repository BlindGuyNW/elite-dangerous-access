"""Speed advice for a hand-flown Supercruise approach, based on how the ETA is changing.

The HUD's ``_desired`` speed value is not the throttle position in Supercruise. With the
throttle untouched under Supercruise Assist it slid from 0.44 to 0.10 as the ship slowed, so it
cannot tell whether the pilot has slowed down. The ETA can. It holds near 7 seconds when the
speed is right and keeps falling when it is not.
"""
from __future__ import annotations

from .i18n import pick

SLOW_DOWN_ETA_S = 11.5
RIGHT_ETA_S = 8.0
TOO_FAST_ETA_S = 5.2
RECOVERED_ETA_S = 6.5
# Advice starts over only after a real change of plan. Easing the throttle makes the ETA jump
# past 16 seconds for a moment, and that alone must not repeat the same line.
REARM_ETA_S = 16.0
REARM_AFTER_S = 10.0
REARM_DISTANCE_RATIO = 1.25
# Seconds of ETA lost per second of flight. Below this the speed is settling by itself.
_STEADY_RATE = 0.25
_RECOVERING_RATE = -0.1

Alert = tuple[str, int, str]


class ApproachSpeedCoach:
    """Turn a series of closing ETA samples into at most one speed instruction at a time.

    The spoken lines leave the seconds out. The ETA assumes the current speed, so on a good
    approach it stays near 7 seconds for half a minute and is no use as a countdown.
    """

    def __init__(self, *, repeat_s: float = 8.0) -> None:
        self._repeat_s = float(repeat_s)
        self.reset()

    def reset(self) -> None:
        self._prev: tuple[float, float] | None = None
        self._closest_km: float | None = None
        self._slow_since: float | None = None
        self._warned_at: float | None = None
        self._start_over()

    def _start_over(self) -> None:
        self._said_slow_down = False
        self._said_right = False
        self._slowing = False

    def update(self, eta_s: float, distance_km: float, now: float, *,
               can_overshoot: bool, hud_warning: bool = False) -> Alert | None:
        """``can_overshoot`` is False while the ship is slow enough to drop at any distance."""
        prev, self._prev = self._prev, (eta_s, now)
        rate = (prev[0] - eta_s) / (now - prev[1]) if prev is not None and now > prev[1] else None
        steady = rate is not None and rate <= _STEADY_RATE

        if self._closest_km is not None and distance_km > self._closest_km * REARM_DISTANCE_RATIO:
            self._start_over()
            self._closest_km = None
        self._closest_km = distance_km if self._closest_km is None else min(self._closest_km, distance_km)

        if self._slowing and eta_s >= RECOVERED_ETA_S:
            self._slowing = False
            self._said_slow_down = self._said_right = True
            return pick('속도 적정, 스로틀을 75%로 설정하세요', 'Speed is right, set throttle to 75%'), 80, 'flight:eta_recovered'
        if eta_s > REARM_ETA_S:
            if self._slow_since is None:
                self._slow_since = now
            elif now - self._slow_since >= REARM_AFTER_S:
                self._start_over()
            return None
        self._slow_since = None

        if eta_s <= TOO_FAST_ETA_S:
            recovering = rate is not None and rate <= _RECOVERING_RATE
            due = self._warned_at is None or now - self._warned_at >= self._repeat_s
            if can_overshoot and due and not recovering and not hud_warning:
                self._warned_at = now
                self._slowing = True
                return pick('접근 과속, 스로틀을 0으로 줄이세요', 'Too fast, set throttle to zero'), 80, 'flight:eta_overspeed'
        elif steady:
            if eta_s <= RIGHT_ETA_S and not self._said_right and not self._slowing:
                self._said_right = True
                return pick('속도 적정', 'Speed is right'), 65, 'flight:eta_right'
        elif eta_s <= SLOW_DOWN_ETA_S and not self._said_slow_down:
            self._said_slow_down = True
            return pick('감속, 스로틀을 75%로 줄이세요', 'Slow down, set throttle to 75%'), 80, 'flight:eta_slow_down'
        return None
