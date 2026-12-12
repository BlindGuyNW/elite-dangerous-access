"""Mocked packet and coordinator boundaries; never opens a real process."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from native.as3_catalog import BUILD_ID
from native.focus_manager_probe import probe_focus_manager, main
from native.test_focus_manager_domain import Memory


class Session(Memory):
    def __init__(self):
        super().__init__()
        self.module_base, self.build_id, self.digest = self.base, BUILD_ID, 'fixture-only'
        self.game = {'pid': 9, 'creation': 17, 'path': str(Path('synthetic.exe').resolve())}
        self.end_failure = False

    def begin(self, *args):
        return {'validated': False, 'pending': True}

    def end(self):
        if self.end_failure:
            raise ValueError('synthetic_native_end_failed')
        return {'validated': True, 'pending': False}

    def object_fields(self, *args):
        raise AssertionError('synthetic packet must not open real objects')


class ProbeTests(unittest.TestCase):
    def collect(self, session, *, end_chain=None, callbacks=1, game=None):
        packet = Mock()
        current = {'chain': {'root': 'current-fixture'}, 'callback_registry': {'methods': {
            'OnInputButton': {'callbacks': [{'target': {'method': session.method}}] * callbacks}}}}
        packet.collect.return_value = current
        packet.chain.return_value = current['chain'] if end_chain is None else end_chain
        with patch('native.focus_manager_probe.InputReceiverPacket', return_value=packet):
            result = probe_focus_manager(session, owner=0x1234, owner_kind='control_options',
                game=session.game if game is None else game, session_id='synthetic')
        return result

    def test_same_packet_fresh_method_and_domain_complete_remain_diagnostic(self):
        result = self.collect(Session())
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual(result['focus_manager_domain']['state'], 'class_descriptor_candidate')
        self.assertFalse(result['singleton_verified'])
        self.assertFalse(result['product_eligible'])

    def test_native_end_owner_chain_and_callback_ambiguity_discard_all_nested_results(self):
        for failure in ('end', 'chain', 'callback'):
            session = Session()
            session.end_failure = failure == 'end'
            result = self.collect(session, end_chain={} if failure == 'chain' else None,
                                  callbacks=2 if failure == 'callback' else 1)
            with self.subTest(failure=failure):
                self.assertFalse(result['complete'])
                self.assertNotIn('focus_manager_domain', result)
                self.assertNotIn('callback_registry', result)

    def test_process_identity_change_is_rejected_before_packet(self):
        session = Session()
        result = self.collect(session, game={**session.game, 'creation': 18})
        self.assertFalse(result['complete'])
        self.assertNotIn('packet_start', result)

    def test_late_coordinator_failure_discards_previously_complete_diagnostic(self):
        session = Session()
        state = {'game': session.game, 'runner': session.game, 'session_id': 'synthetic',
                 'launch_token': 'one', 'build_id': BUILD_ID}
        completed = {'complete': True, 'product_eligible': False, 'focus_manager_domain': {'state': 'candidate'},
                     'callback_registry': {'methods': {}}, 'chain': {'root': 'test'}}
        with tempfile.TemporaryDirectory() as directory, \
                patch('native.focus_manager_probe.require_current_state', side_effect=[
                    (state, None, {}), (state, None, {}), ({**state, 'launch_token': 'two'}, None, {})]), \
                patch('native.focus_manager_probe.BatchWatchSession') as factory, \
                patch('native.focus_manager_probe.probe_focus_manager', return_value=completed), \
                patch('builtins.print'):
            factory.return_value.__enter__.return_value = session
            output = Path(directory) / 'capture'
            code = main(['--state', 'synthetic', '--owner', '0x1234', '--owner-kind', 'control_options',
                         '--collector', 'fixture-not-executed', '--output', str(output)])
            result = json.loads((output / 'summary.json').read_text())
        self.assertEqual(code, 2)
        self.assertFalse(result['complete'])
        self.assertNotIn('focus_manager_domain', result)
        self.assertNotIn('callback_registry', result)
        self.assertNotIn('chain', result)


if __name__ == '__main__':
    unittest.main()
