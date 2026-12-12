"""Composed byte fixture and invalidation checks; no game process access."""
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from native.test_ui_scheduler_registry import Memory
from native.ui_scheduler_registry import BUILD_ID, IMAGE_SIZE, REGISTRY_RVA
from native import ui_scheduler_registry_probe as module


class Session(Memory):
    def __init__(self):
        super().__init__()
        self.module_base, self.module_size = self.base, IMAGE_SIZE
        self.build_id = BUILD_ID
        self.game = {'pid': 71, 'creation': 92, 'path': str(Path('invented.exe').resolve())}
        self.packet_id, self.command_id = None, 0
        self.end_pending = self.end_failure = False

    def begin(self, *_):
        self.packet_id = 1
        self.command_id = 1
        return {'packet_id': 1, 'pending': True, 'validated': False}

    def read(self, *args):
        self.command_id += 1
        return super().read(*args)

    def module_read(self, *args):
        self.command_id += 1
        return super().module_read(*args)

    def end(self):
        if self.end_failure:
            raise ValueError('fixture_end_failure')
        self.packet_id = None
        return {'pending': self.end_pending, 'validated': not self.end_pending}


class RegistryProbeTests(unittest.TestCase):
    def run_probe(self, session, *, changed=False, game=None):
        packet = Mock()
        packet.collect.return_value = {'chain': {'activity': '0x888'},
            'button_ownership': {'component': hex(session.component), 'manager': hex(session.manager)}}
        packet.chain.return_value = {'activity': '0x999' if changed else '0x888'}
        with patch.object(module, 'InputReceiverPacket', return_value=packet):
            return module.probe_registry(session, owner=0x888, owner_kind='control_options',
                game=game or session.game, session_id='invented')

    def test_actual_helper_has_uncached_internal_and_final_rechecks(self):
        session = Session()
        result = self.run_probe(session)
        self.assertTrue(result['complete'], result.get('error'))
        self.assertTrue(result['scheduler_registry']['dispatch_membership_verified'])
        self.assertFalse(result['product_eligible'])
        for (kind, _), count in session.counts.items():
            self.assertGreaterEqual(count, 4 if kind == 'module' else 3)

    def test_native_end_failure_pending_and_owner_change_discard_all_nested_data(self):
        for failure in ('pending', 'exception', 'owner'):
            with self.subTest(failure=failure):
                session = Session()
                session.end_pending = failure == 'pending'
                session.end_failure = failure == 'exception'
                result = self.run_probe(session, changed=failure == 'owner')
                self.assertFalse(result['complete'])
                for key in ('chain', 'button_ownership', 'scheduler_registry'):
                    self.assertNotIn(key, result)

    def test_module_root_changes_after_first_observation_are_not_cached(self):
        session = Session()
        def changed(memory, key, result):
            if key == ('module', (REGISTRY_RVA + 0x30, 16)) and memory.counts[key] == 1:
                memory.pack(memory.g + 0x30, '<Q', 4)
            return result
        session.after_call = changed
        result = self.run_probe(session)
        self.assertFalse(result['complete'])
        self.assertNotIn('scheduler_registry', result)
        self.assertIn('changed', result['error']['message'])

    def test_wrong_game_never_begins_native_packet(self):
        session = Session()
        result = self.run_probe(session, game={**session.game, 'creation': 93})
        self.assertFalse(result['complete'])
        self.assertIsNone(session.packet_id)
        self.assertEqual(session.calls, [])


if __name__ == '__main__':
    unittest.main()
