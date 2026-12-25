"""The keys say that something could not be read, and not that there is nothing."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import time
import unittest

from elite_access.accessibility import AccessibilityEngine
from elite_access.dashboard import ShipDashboard
from elite_access.docking_monitor import ManualDockingMonitor
from elite_access.i18n import use_language
from elite_access.radar_readouts import RADAR_UNREAD
from elite_access.runtime.hotkeys import HotkeysMixin
from elite_access.ship_computer_monitor import ShipComputerMonitor
from elite_access.star_avoidance import StarAvoidanceAdvisor
from elite_access.ui import UIProvider
from native.radar_bridge import RadarSnapshot


class _Ship(HotkeysMixin):
    """A provider without a running thread answers every request with None, like one whose reads fail."""

    def __init__(self, **states):
        self.states, self.said, self.state = states, [], {}
        self.engine = SimpleNamespace(make_message=lambda text, *_a, **_k: text)
        self.provider = UIProvider(Path('C:/synthetic'), host_check=lambda _ctx, _h: None)
        self.controller = self.bindings = self.alarm_settle = self._docking_pad_number = None
        self.ship_computer_monitor, self.star_avoidance = ShipComputerMonitor(), StarAvoidanceAdvisor()
        self.docking_monitor = ManualDockingMonitor()
        self._ship_computer_samples = SimpleNamespace(empty=lambda: True)
        self._sc_monitor_active = True
        self._docking_granted_active = True

    def _read_valid_state(self, state_id):
        return self.states.get(state_id)

    def _refresh_owner_after_blocking_call(self):
        return True

    def _poll_ship_computer_monitor(self, **_kw):
        pass

    def _sync_latest_radar_from_provider(self, **_kw):
        pass

    def _resolve_live_compass_snapshot(self, snap, **_kw):
        return snap

    def _fresh_hud_target_meta(self, **_kw):
        return None, None

    def _human_input_probe(self):
        return False, 0

    def deliver(self, messages):
        self.said += messages

    def record(self, *_args):
        pass

    def press(self, topic):
        self.said = []
        self._handle_hud_hotkey(topic)
        return self.said[-1]


class UnreadAnswers(unittest.TestCase):
    def run(self, result=None):
        with use_language('en'):
            return super().run(result)

    def test_each_key_says_that_it_could_not_read(self):
        for topic, text in (
            ('compass_angle', "The compass can't be read right now"), ('objectives', "Objectives can't be read right now"),
            ('ship_messages', "Ship computer messages can't be read right now"), ('radar_status', RADAR_UNREAD[1]),
            ('docking_status', "Landing pad alignment can't be read right now"),
        ):
            with self.subTest(topic):
                self.assertIn(text, _Ship().press(topic))

    def test_a_reading_from_a_moment_ago_still_answers(self):
        ship = _Ship()
        ship.provider._last_sc_snapshot, ship.provider._last_sc_ns = SimpleNamespace(), time.monotonic_ns()
        self.assertEqual(ship.press('objectives'), 'No active objectives or tutorial prompts')
        self.assertEqual(ship.press('ship_messages'), 'No recent ship computer messages or live module faults')

    def test_a_scanner_that_is_off_is_not_called_unreadable(self):
        ship = _Ship()
        ship.provider._last_radar_snapshot, ship.provider._last_radar_ns = RadarSnapshot(visible=False), time.monotonic_ns()
        self.assertEqual(ship.press('radar_status'), '3D radar is currently inactive')
        self.assertEqual(_Ship(**{'vehicle.docked': True}).press('radar_status'), '3D radar is currently inactive')

    def test_the_dashboard_does_not_call_a_hold_with_cargo_empty(self):
        for count, expected in ((700, "the list can't be read right now"), (0, 'cargo hold empty')):
            with self.subTest(count=count):
                engine = AccessibilityEngine()
                engine.companion_snapshot = lambda name: {'Count': count, 'Inventory': []} if name == 'Cargo' else None
                texts = [i.value_text for i in ShipDashboard(engine)._build_category_items('cargo_missions')]
                self.assertTrue(any(expected in text for text in texts), texts)


if __name__ == '__main__':
    unittest.main()
