"""Supercruise Assist can be switched on without flying the ship, for example after an overshoot."""
from __future__ import annotations

from types import SimpleNamespace
import unittest

from elite_access.destination import build_destination_readout
from elite_access.i18n import use_language
from elite_access.runtime.assist_line import AssistLineMixin
from native.scaleform.models import HudTelemetrySnapshot


class _Ship(AssistLineMixin):
    def __init__(self):
        self.now, self.spoken, self.target, self.read_at = 100.0, [], -1, 0.0
        self.states = {'flight.supercruise': True, 'flight.supercruise_assist': False, 'location.system': 'Matet'}
        self.engine = SimpleNamespace(make_message=lambda text, *_a, **_k: text, companion_snapshot=lambda _n: None)
        self.controller = SimpleNamespace(verbosity='normal')

    def _is_in_game_cockpit(self):
        return True

    def _read_valid_state(self, state_id):
        return self.states.get(state_id)

    def _latest_ship_state_snapshot(self):
        assist = None if self.seen is None else SimpleNamespace(supercruise_assist_target=self.seen)
        return SimpleNamespace(assist=assist, nav_target=None, captured_mono=self.read_at)

    seen = -1

    def deliver(self, messages):
        self.spoken += messages

    def fly(self, seconds, *, flying=None, target=None, supercruise=None):
        """Change what the game holds and let time pass. The ship is read once a second, the flags at once."""
        if flying is not None:
            self.states['flight.supercruise_assist'] = flying
        if supercruise is not None:
            self.states['flight.supercruise'] = supercruise
        if target is not None:
            self.target = target
        self.spoken = []
        with use_language('en'):
            for _ in range(round(seconds * 10)):
                self.now += 0.1
                if self.now - self.read_at >= 1.0 and self.seen is not None:
                    self.seen, self.read_at = self.target, self.now
                self._poll_assist_line(self.now)
        return self.spoken


class AssistLineTests(unittest.TestCase):
    def test_the_recorded_overshoot(self):
        ship = _Ship()
        self.assertEqual(ship.fly(3), [])
        self.assertEqual(ship.fly(6, target=12012), ['Supercruise Assist waiting'])
        self.assertEqual(ship.fly(10, flying=True), ['Supercruise Assist active'])
        self.assertEqual(ship.fly(100, flying=False), ['Supercruise Assist waiting'])
        self.assertEqual(ship.fly(60, flying=True), ['Supercruise Assist active'])
        self.assertEqual(ship.fly(5, flying=False, target=-1, supercruise=False), ['Supercruise Assist off'])

    def test_switched_off_in_the_panel_never_says_waiting(self):
        for part in range(10):  # wherever the change falls between two readings of the ship
            ship = _Ship()
            ship.fly(3)
            ship.fly(5, flying=True, target=12012)
            ship.fly(part / 10)
            self.assertEqual(ship.fly(6, flying=False, target=-1), ['Supercruise Assist off'])

    def test_switched_on_while_lined_up_says_only_active(self):
        ship = _Ship()
        ship.fly(3)
        self.assertEqual(ship.fly(0.5, target=12012) + ship.fly(5, flying=True), ['Supercruise Assist active'])

    def test_a_game_version_without_the_reading_goes_by_the_flag(self):
        ship = _Ship()
        ship.seen = None
        ship.fly(3)
        self.assertEqual(ship.fly(3, flying=True), ['Supercruise Assist active'])
        self.assertEqual(ship.fly(6, flying=False), ['Supercruise Assist off'])

    def test_left_alt_d_names_the_state(self):
        hud = HudTelemetrySnapshot(cruise_name='Coelho Station', cruise_distance='30.2Ls', validated=True)
        for flying, target, end in ((True, 12012, 'Supercruise Assist active'), (False, 12012, 'Supercruise Assist waiting'),
                                    (False, -1, '30.2 light seconds')):
            ship = _Ship()
            ship.states['flight.supercruise_assist'], ship.seen = flying, target
            with self.subTest(end=end), use_language('en'):
                text = build_destination_readout(ship, hud, supercruise=True, receding=False)
                self.assertTrue(text.endswith(end), text)


if __name__ == '__main__':
    unittest.main()
