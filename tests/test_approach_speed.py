"""Supercruise speed advice must follow the ETA, not the HUD's desired-speed value."""
from __future__ import annotations

import unittest

from elite_access.approach_speed import ApproachSpeedCoach
from elite_access.flight_monitor import FlightStateMonitor
from elite_access.i18n import use_language
from native.scaleform.models import HudTelemetrySnapshot


def _fly(etas, step=1.0, **kwargs):
    coach = ApproachSpeedCoach()
    kwargs.setdefault('can_overshoot', True)
    alerts = [coach.update(eta, i * step, **kwargs) for i, eta in enumerate(etas)]
    return [alert[2].removeprefix('flight:eta_') + ('' if '75%' not in alert[0] else ' 75') if alert else None for alert in alerts]


class ApproachSpeedCoachTests(unittest.TestCase):
    def setUp(self):
        ctx = use_language('en')
        ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)

    def test_falling_eta_is_told_to_slow_down_every_time(self):
        self.assertEqual(_fly([14, 10, 7, 4.8]), [None, 'prep 75', 'seven 75', 'overspeed'])

    def test_steady_eta_is_not_told_to_change_anything(self):
        self.assertEqual(_fly([10.3, 10.2, 8.4, 7.4, 7.3, 7.3])[2:], [None, 'seven 75', None, None])
        self.assertEqual(_fly([8.2, 8.1, 7.9, 7.8]), [None, None, 'seven', None])

    def test_too_fast_warning_waits_while_slowing_then_says_when_speed_is_right(self):
        self.assertEqual(
            _fly([7, 4.5, 4.0, 4.4, 5.0, 5.9, 6.8, 7.0], step=2.0),
            ['seven 75', 'overspeed', None, None, None, None, 'recovered 75', None],
        )

    def test_too_fast_warning_repeats_when_nothing_changes(self):
        self.assertEqual(_fly([7, 4.5, 4.4, 4.3, 4.2, 4.1], step=2.0).count('overspeed'), 2)

    def test_slow_ship_and_hud_warning_are_left_alone(self):
        self.assertEqual(_fly([7, 4.5], can_overshoot=False), ['seven 75', None])
        self.assertEqual(_fly([7, 4.5], hud_warning=True), ['seven 75', None])

    def test_backing_far_off_starts_over(self):
        self.assertEqual(_fly([10, 7, 30, 10, 7]), ['prep 75', 'seven 75', None, 'prep 75', 'seven 75'])


class FlightMonitorAdviceTests(unittest.TestCase):
    def test_low_desired_value_no_longer_means_already_slow(self):
        # Recorded on build b1e9c86c near Dromi 3 a. The value read 0.53 while the ship overshot.
        for lang, expected in (
            ('en', ['ETA about 10 seconds, set throttle to 75% now', 'ETA 7 seconds, set throttle to 75% now',
                    'Approaching too fast, set throttle to zero']),
            ('ko', ['도달 약 10초, 지금 스로틀을 75%로 줄이세요', '도달 7초, 지금 스로틀을 75%로 줄이세요',
                    '접근 과속, 스로틀을 0으로 줄이세요']),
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
