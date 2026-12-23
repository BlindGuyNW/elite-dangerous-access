"""Speed advice for a hand-flown Supercruise approach, based on how the ETA is changing.

The HUD's ``_desired`` speed value is not the throttle position in Supercruise. With the
throttle untouched under Supercruise Assist it slid from 0.44 to 0.10 as the ship slowed, so it
cannot tell whether the pilot has slowed down. The ETA can. It holds near 7 seconds when the
speed is right and keeps falling when it is not.
"""
from __future__ import annotations

from .i18n import pick

ETA_PREPARE_S = (8.5, 11.5)
ETA_SEVEN_S = (5.2, 8.0)
ETA_RECOVERED_S = 6.5
ETA_REARM_S = 16.0
# Seconds of ETA lost per second of flight. Below this the speed is settling by itself.
_STEADY_RATE = 0.25
_RECOVERING_RATE = -0.1

Alert = tuple[str, int, str]


class ApproachSpeedCoach:
    """Turn a series of closing ETA samples into at most one speed instruction at a time."""

    def __init__(self, *, repeat_s: float = 8.0) -> None:
        self._repeat_s = float(repeat_s)
        self.reset()

    def reset(self) -> None:
        self._prev: tuple[float, float] | None = None
        self._prepared = False
        self._seven = False
        self._slowing = False
        self._warned_at: float | None = None

    def update(self, eta_s: float, now: float, *, can_overshoot: bool, hud_warning: bool = False) -> Alert | None:
        """``can_overshoot`` is False while the ship is slow enough to drop at any distance."""
        prev, self._prev = self._prev, (eta_s, now)
        rate = (prev[0] - eta_s) / (now - prev[1]) if prev is not None and now > prev[1] else None
        steady = rate is not None and rate <= _STEADY_RATE

        if eta_s > ETA_REARM_S:
            self._prepared = self._seven = self._slowing = False
            return None
        if self._slowing and eta_s >= ETA_RECOVERED_S:
            self._slowing = False
            self._prepared = self._seven = True
            return pick('속도 적정, 스로틀을 75%로 설정하세요', 'Speed is right, set throttle to 75%'), 80, 'flight:eta_recovered'
        if ETA_PREPARE_S[0] < eta_s <= ETA_PREPARE_S[1] and not self._prepared and not self._seven:
            self._prepared = True
            if steady:
                return pick('도달 약 10초', 'ETA about 10 seconds'), 65, 'flight:eta_prep'
            return pick('도달 약 10초, 지금 스로틀을 75%로 줄이세요', 'ETA about 10 seconds, set throttle to 75% now'), 80, 'flight:eta_prep'
        if ETA_SEVEN_S[0] < eta_s <= ETA_SEVEN_S[1] and not self._seven:
            self._seven = True
            if steady:
                return pick('도달 7초, 속도 적정', 'ETA 7 seconds, speed is right'), 80, 'flight:eta_seven'
            return pick('도달 7초, 지금 스로틀을 75%로 줄이세요', 'ETA 7 seconds, set throttle to 75% now'), 80, 'flight:eta_seven'
        if eta_s <= ETA_SEVEN_S[0] and can_overshoot:
            self._seven = True
            recovering = rate is not None and rate <= _RECOVERING_RATE
            due = self._warned_at is None or now - self._warned_at >= self._repeat_s
            if due and not recovering and not hud_warning:
                self._warned_at = now
                self._slowing = True
                return pick('접근 과속, 스로틀을 0으로 줄이세요', 'Approaching too fast, set throttle to zero'), 80, 'flight:eta_overspeed'
        return None
