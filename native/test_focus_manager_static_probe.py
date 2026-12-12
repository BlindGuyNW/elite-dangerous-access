"""Mock-only coordinator/native-end rejection tests, no real processes."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from native.as3_catalog import BUILD_ID
from native.focus_manager_static_probe import probe_focus_manager_static, main
from native.test_focus_manager_static import Memory


class Session(Memory):
    def __init__(self):
        super().__init__()
        self.module_base, self.build_id, self.digest = self.base, BUILD_ID, 'fixture-only'
        self.game = {'pid': 19, 'creation': 117, 'path': str(Path('synthetic.exe').resolve())}
        self.end_failure, self.end_pending = False, False

    def begin(self, *args):
        return {'validated': False, 'pending': True}

    def end(self):
        if self.end_failure:
            raise ValueError('synthetic_native_end_failure')
        return {'validated': not self.end_pending, 'pending': self.end_pending}


class ProbeTests(unittest.TestCase):
    def collect(self, session, *, end_chain=None, callbacks=1, game=None):
        packet = Mock()
        current = {'chain': {'owner': 'fresh'}, 'callback_registry': {'methods': {
            'OnInputButton': {'callbacks': [{'target': {'method': session.method}}] * callbacks}}}}
        packet.collect.return_value = current
        packet.chain.return_value = current['chain'] if end_chain is None else end_chain
        with patch('native.focus_manager_static_probe.InputReceiverPacket', return_value=packet):
            return probe_focus_manager_static(session, owner=0x3450, owner_kind='control_options',
                game=session.game if game is None else game, session_id='synthetic')

    def test_same_packet_materialized_class_getter_stays_research_only(self):
        result = self.collect(Session())
        self.assertTrue(result['complete'], result.get('error'))
        self.assertTrue(result['focus_manager_static']['global_qname_class_cache_match'])
        self.assertFalse(result['singleton_verified'])
        self.assertFalse(result['product_eligible'])

    def test_end_failure_pending_owner_change_and_ambiguous_callback_drop_all_results(self):
        for failure in ('end', 'pending', 'chain', 'callback'):
            s = Session()
            s.end_failure, s.end_pending = failure == 'end', failure == 'pending'
            result = self.collect(s, end_chain={} if failure == 'chain' else None,
                                  callbacks=2 if failure == 'callback' else 1)
            with self.subTest(failure=failure):
                self.assertFalse(result['complete'])
                self.assertNotIn('focus_manager_static', result)
                self.assertNotIn('callback_registry', result)

    def test_new_process_identity_or_build_rejected_before_begin(self):
        for failure in ('creation', 'pid', 'build'):
            s = Session()
            game = dict(s.game)
            if failure == 'build': s.build_id = 'other'
            else: game[failure] += 1
            result = self.collect(s, game=game)
            with self.subTest(failure=failure):
                self.assertFalse(result['complete'])
                self.assertNotIn('packet_start', result)

    def test_native_success_then_coordinator_change_removes_nested_candidates(self):
        s = Session()
        state = {'game': s.game, 'runner': s.game, 'session_id': 'synthetic',
                 'launch_token': 'old', 'build_id': BUILD_ID}
        complete = self.collect(s)
        with tempfile.TemporaryDirectory() as directory, \
                patch('native.focus_manager_static_probe.require_current_state', side_effect=[
                    (state, None, {}), (state, None, {}), ({**state, 'launch_token': 'new'}, None, {})]), \
                patch('native.focus_manager_static_probe.BatchWatchSession') as factory, \
                patch('native.focus_manager_static_probe.probe_focus_manager_static', return_value=complete), \
                patch('builtins.print'):
            factory.return_value.__enter__.return_value = s
            out = Path(directory) / 'capture'
            code = main(['--state', 'fixture', '--owner', '0x3450', '--owner-kind', 'control_options',
                         '--collector', 'fixture-never-executed', '--output', str(out)])
            result = json.loads((out / 'summary.json').read_text())
        self.assertEqual(code, 2)
        self.assertFalse(result['complete'])
        self.assertNotIn('focus_manager_static', result)
        self.assertNotIn('callback_registry', result)


if __name__ == '__main__':
    unittest.main()
