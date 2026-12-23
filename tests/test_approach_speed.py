"""Supercruise speed advice must follow the ETA, not the HUD's desired-speed value."""
from __future__ import annotations

import unittest

from elite_access.approach_speed import ApproachSpeedCoach
from elite_access.flight_monitor import FlightStateMonitor
from elite_access.i18n import use_language
from native.scaleform.models import HudTelemetrySnapshot


def _fly(etas, step=1.0, distances=None, **kwargs):
    coach = ApproachSpeedCoach()
    kwargs.setdefault('can_overshoot', True)
    distances = distances or [100_000.0 - i for i in range(len(etas))]
    alerts = [coach.update(eta, km, i * step, **kwargs) for i, (eta, km) in enumerate(zip(etas, distances))]
    return [alert[2].removeprefix('flight:eta_') if alert else None for alert in alerts]


class ApproachSpeedCoachTests(unittest.TestCase):
    def test_falling_eta_is_told_to_slow_down_then_to_stop(self):
        self.assertEqual(_fly([14, 10, 7, 4.8]), [None, 'slow_down', None, 'overspeed'])

    def test_steady_eta_near_seven_is_right_once(self):
        self.assertEqual(_fly([9, 7.6, 7.4, 7.3, 7.3, 7.2]), ['slow_down', None, 'right', None, None, None])

    def test_easing_the_throttle_does_not_repeat_the_line(self):
        # Four "set throttle to 75%" lines were spoken in 34 seconds on a flight like this.
        self.assertEqual(_fly([10, 25, 10, 8.5, 30, 28, 10, 14, 10], step=2.0).count('slow_down'), 1)

    def test_advice_returns_after_a_long_slow_stretch_or_after_backing_off(self):
        self.assertEqual(_fly([10] + [40] * 7 + [10], step=2.0).count('slow_down'), 2)
        self.assertEqual(_fly([10, 9, 10.5, 9], distances=[1000.0, 900.0, 5000.0, 4500.0]).count('slow_down'), 2)

    def test_too_fast_warning_waits_while_slowing_then_says_when_speed_is_right(self):
        self.assertEqual(
            _fly([7, 4.5, 4.0, 4.4, 5.0, 5.9, 6.8, 7.0], step=2.0),
            ['slow_down', 'overspeed', None, None, None, None, 'recovered', None],
        )
        self.assertEqual(_fly([7, 4.5, 40], step=2.0)[-1], 'recovered')

    def test_too_fast_warning_repeats_when_nothing_changes(self):
        self.assertEqual(_fly([7, 4.5, 4.4, 4.3, 4.2, 4.1], step=2.0).count('overspeed'), 2)

    def test_slow_ship_and_hud_warning_are_left_alone(self):
        self.assertEqual(_fly([7, 4.5], can_overshoot=False), ['slow_down', None])
        self.assertEqual(_fly([7, 4.5], hud_warning=True), ['slow_down', None])


class FlightMonitorAdviceTests(unittest.TestCase):
    def test_low_desired_value_no_longer_means_already_slow(self):
        # Recorded on build b1e9c86c near Dromi 3 a. The value read 0.53 while the ship overshot.
        for lang, expected in (
            ('en', ['Slow down, set throttle to 75%', 'Too fast, set throttle to zero']),
            ('ko', ['감속, 스로틀을 75%로 줄이세요', '접근 과속, 스로틀을 0으로 줄이세요']),
        ):
            with self.subTest(lang=lang), use_language(lang):
                mon, spoken = FlightStateMonitor(), []
                for at, distance in enumerate(('144Ls', '98.0Ls', '69.0Ls', '45.0Ls'), start=1):
                    snap = HudTelemetrySnapshot(target_name='Mission', cruise_distance=distance, speed_text='9.83c',
                                                throttle_desired=0.5345, validated=True)
                    spoken += [text for text, _, _ in mon.update(snap, supercruise=True, docked=False, now_mono=float(at))]
                self.assertEqual(spoken, expected)


if __name__ == '__main__':
    unittest.main()
