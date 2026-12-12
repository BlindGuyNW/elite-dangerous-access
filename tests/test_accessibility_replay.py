from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from elite_access.accessibility import AccessibilityEngine
from elite_access.accessibility_replay import replay_accessibility
from elite_access.official_ingress import OFFICIAL_RECEIPT_CONTRACT, append_official_sample
from elite_access.protocol import Observation, ProtocolError
from test_official_ingress import make_sample


class AccessibilityReplayTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.trace = Path(self.temporary.name) / 'observations.jsonl'
        self.time = datetime(2026, 11, 4, 1, tzinfo=timezone.utc)
        self.rows = []
        self.game = {'pid': 100, 'creation': 100000, 'path': 'C:\\Game\\EliteDangerous64.exe'}

    def append(self, source, kind, payload, seconds=0):
        row = Observation('build', 'session', len(self.rows)+1,
                          (self.time + timedelta(seconds=seconds)).isoformat(), source, kind, payload).to_dict()
        self.rows.append(row)
        return row

    def status(self, seconds=0):
        return self.append('status', 'Status', {'event': 'Status',
            'timestamp': (self.time + timedelta(seconds=seconds)).isoformat(),
            'Flags': 1 << 24, 'Fuel': {'FuelMain': 2}}, seconds)

    def identity(self):
        self.append('system', 'game_identified', {'identity': self.game, 'owned': True})

    def product_cycle(self, generation, seconds=0, *, contract=True):
        context = {'build_id': 'build', 'session_id': 'session', 'generation': generation,
                   'pid': self.game['pid'], 'creation': self.game['creation'], 'executable': self.game['path']}
        payload = {'context': context}
        if contract:
            payload['official_receipt_contract'] = OFFICIAL_RECEIPT_CONTRACT
        self.append('system', 'product_cycle_started', payload, seconds)

    def official(self, source='status', event='Status', *, seconds=0, read_at=None, reader=None, revision=1, **fields):
        received = self.time + timedelta(seconds=seconds if read_at is None else read_at)
        payload = {'event': event, 'timestamp': received.isoformat(), **fields}
        run_id = reader or ('a' if source == 'status' else 'b') * 32
        sample = make_sample(payload, source=source, reader=run_id, received=received, revision=revision)
        row = append_official_sample(lambda s, k, v: self.append(s, k, v, seconds), sample,
                                     source=source, reader_run_id=run_id)
        return row, sample

    def exit(self, **changes):
        proof = {'identity': self.game, 'status': 'exited', 'running': False,
                 'method': 'verified_handle_wait', 'handle_verified': True, 'signaled': True,
                 'exit_code': 0, 'expected': True}
        proof.update(changes)
        return self.append('system', 'process_exit_verified', proof, 10)

    def run_trace(self, *, strict=True, state_path=None, require_official_receipts=False):
        raw = b''.join((json.dumps(row)+'\n').encode('utf8') for row in self.rows)
        self.trace.write_bytes(raw)
        before = hashlib.sha256(raw).hexdigest()
        result = replay_accessibility(self.trace, strict=strict, state_path=state_path,
                                      require_official_receipts=require_official_receipts)
        self.assertEqual(hashlib.sha256(self.trace.read_bytes()).hexdigest(), before)
        self.assertFalse(result['accessibility']['live_output_allowed'])
        self.assertTrue(all(not message['live_eligible'] for message in result['accessibility']['speech']))
        return result['accessibility']

    def test_ineligible_raw_advances_time_only_and_cannot_renew_unchanged_status(self):
        first = self.status()
        self.append('visual', 'semantic_state', {'label': 'not a menu'}, 10)
        final = self.run_trace()
        states = {item['id']: item for item in final['states']}
        self.assertEqual(states['fuel.main']['status'], 'last_known')
        self.assertEqual(states['fuel.main']['received_timestamp'], first['observed_at'])
        self.assertEqual(states['menu.focus']['status'], 'unknown')
        self.append('status', 'Status', first['payload'], 11)
        final = self.run_trace()
        self.assertEqual(next(item for item in final['states'] if item['id']=='fuel.main')['status'], 'last_known')
        self.assertEqual(final['rejections']['official_event_stale_or_future'], 1)

    def test_recorded_same_handle_exit_expires_then_discards_session(self):
        self.identity()
        self.status()
        self.exit()
        self.append('system', 'final_note', {}, 20)
        final = self.run_trace()
        self.assertIn('fuel.main', final['last_known_before_recorded_exit'])
        self.assertFalse(final['session_active'])
        self.assertEqual(final['timeline_at'], (self.time+timedelta(seconds=20)).isoformat())
        self.assertTrue(all(item['status']=='unknown' for item in final['states']))
        self.assertTrue(final['lifecycle_end']['normal_exit_recorded'])

    def test_crash_exit_discards_state_without_claiming_normal_exit(self):
        self.identity()
        self.status()
        self.exit(exit_code=0x80000004, expected=False)
        final = self.run_trace()
        self.assertFalse(final['session_active'])
        self.assertFalse(final['lifecycle_end']['normal_exit_recorded'])

    def test_unknown_or_different_identity_exit_does_not_end_session(self):
        variants = [{'signaled': False}, {'running': None}, {'handle_verified': False},
                    {'method': 'pid_missing'}, {'exit_code': True},
                    {'identity': {**self.game, 'creation': 100001}}]
        for changes in variants:
            with self.subTest(changes=changes):
                self.rows=[]
                self.identity()
                self.status()
                self.exit(**changes)
                final=self.run_trace()
                self.assertTrue(final['session_active'])
                self.assertEqual(final['diagnostics'][-1]['code'],'unverified_process_exit')

    def test_native_or_unidentified_exit_string_is_not_a_lifecycle_event(self):
        self.status()
        self.exit()
        self.rows[-1]['source']='native'
        self.assertTrue(self.run_trace()['session_active'])
        self.rows[-1]['source']='system'
        self.assertTrue(self.run_trace()['session_active'])

    def test_identity_replacement_closes_session_without_reusing_old_state(self):
        self.identity()
        self.status()
        self.append('system','game_identified',{'identity':{**self.game,'creation':200000}},2)
        final=self.run_trace()
        self.assertFalse(final['session_active'])
        self.assertEqual(final['lifecycle_end']['reason'],'game_identity_conflict')
        self.assertTrue(all(item['status']=='unknown' for item in final['states']))

    def test_regressed_envelope_does_not_rewind_or_revive_evidence(self):
        first=self.status()
        self.append('system','tick',{},10)
        self.append('status','Status',first['payload'],1)
        final=self.run_trace()
        self.assertEqual(final['timeline_at'],(self.time+timedelta(seconds=10)).isoformat())
        self.assertEqual(final['diagnostics'][-1]['code'],'timeline_timestamp_regressed')
        self.assertEqual(next(item for item in final['states'] if item['id']=='fuel.main')['status'],'last_known')

    def test_clock_api_rejects_live_foreign_malformed_and_repeated_envelopes(self):
        row=self.status()
        live=AccessibilityEngine(expected_build_id='build',expected_session_id='session')
        with self.assertRaises(RuntimeError): live.advance_replay_time(row)
        replay=AccessibilityEngine(live=False,expected_build_id='build',expected_session_id='session')
        replay.advance_replay_time(row)
        for change in [{'session_id':'foreign','seq':2},{'build_id':'foreign','seq':2},
                       {'observed_at':'invalid','seq':2}, {'seq':1}]:
            with self.subTest(change=change), self.assertRaises(ProtocolError):
                replay.advance_replay_time({**row,**change})
        self.assertEqual(replay._clock(),self.time)
        self.assertTrue(all(item.status=='unknown' for item in replay.list_states()))

    def test_final_state_requires_explicit_trace_binding_and_strong_exit_proof(self):
        self.identity()
        self.status()
        proof=self.exit()['payload']
        self.rows.pop()
        state={'phase':'closed','build_id':'build','session_id':'session','game':self.game,
               'trace_path':str(self.trace),'game_exit':proof}
        path=self.trace.parent/'state.json'
        for change in [{'session_id':'foreign'}, {'trace_path':str(self.trace.parent/'other.jsonl')},
                       {'game_exit':{**proof,'signaled':False}}, {'game':{**self.game,'pid':101}}]:
            with self.subTest(change=change):
                path.write_text(json.dumps({**state,**change}),encoding='utf8')
                self.assertTrue(self.run_trace(state_path=path)['session_active'])
        path.write_text(json.dumps(state),encoding='utf8')
        final=self.run_trace(state_path=path)
        self.assertFalse(final['session_active'])
        self.assertEqual(final['lifecycle_end']['reason'],'recorded_final_state_exit')

    def test_incomplete_exit_tail_cannot_end_a_valid_prefix(self):
        self.identity()
        self.status()
        exit_row=self.exit()
        raw=b''.join((json.dumps(row)+'\n').encode('utf8') for row in self.rows[:-1])
        self.trace.write_bytes(raw+json.dumps(exit_row).encode('utf8'))
        result=replay_accessibility(self.trace)
        self.assertFalse(result['complete'])
        self.assertTrue(result['accessibility']['session_active'])
        self.assertIsNone(result['accessibility']['lifecycle_end'])

    def test_paired_receipt_uses_read_completion_and_keeps_ingress_time(self):
        source_time = (self.time + timedelta(seconds=1)).isoformat()
        row, sample = self.official(seconds=3, read_at=0, timestamp=source_time,
                                    Flags=1 << 24, Fuel={'FuelMain': 2})
        self.append('system', 'tick', {}, 5.1)
        result = self.run_trace()
        fuel = next(item for item in result['states'] if item['id'] == 'fuel.main')
        self.assertEqual((fuel['status'], fuel['value']), ('last_known', 2))
        self.assertEqual(fuel['source_timestamp'], source_time)
        self.assertEqual(fuel['received_timestamp'], sample.origin.read_completed_at)
        evidence, = fuel['evidence']
        self.assertEqual(evidence['ingress_timestamp'], row['observed_at'])
        self.assertEqual(evidence['receipt_basis'], 'recorded_reader')
        self.assertFalse(evidence['origin']['writer_process_verified'])
        self.assertEqual(result['official_receipts'], {'paired_receipts': 1})

    def test_bad_receipt_cannot_upgrade_or_bind_a_different_reader(self):
        for fault in ('hash', 'source', 'untrusted_writer', 'future_receipt', 'envelope_event', 'duplicate'):
            with self.subTest(fault=fault):
                self.rows = []
                row, _ = self.official(seconds=1, read_at=2 if fault == 'future_receipt' else 1,
                                       reader='c' * 32, Flags=1 << 24, Fuel={'FuelMain': 9})
                bad = self.rows[-1]['payload']
                if fault == 'hash':
                    bad['canonical_payload_sha256'] = bad['origin']['canonical_payload_sha256'] = 'a' * 64
                elif fault == 'source':
                    bad['source'] = 'journal'
                elif fault == 'untrusted_writer':
                    bad['origin']['writer_process_verified'] = True
                elif fault == 'envelope_event':
                    row['kind'] = 'different'
                elif fault == 'duplicate':
                    self.append('system', 'official_source_receipt', bad, 1)
                self.official(seconds=3, Flags=1 << 24, Fuel={'FuelMain': 2})
                result = self.run_trace()
                fuel = next(item for item in result['states'] if item['id'] == 'fuel.main')
                self.assertEqual((fuel['status'], fuel['value']), ('current', 2))
                self.assertEqual(result['official_receipts'], {'unverified': 1, 'paired_receipts': 1})

    def test_new_contract_rejects_missing_receipt_at_complete_line_boundary(self):
        self.identity()
        self.product_cycle(1)
        self.status()
        result = self.run_trace()
        self.assertEqual(result['official_receipts'], {'unverified': 1})
        self.assertTrue(all(item['status'] == 'unknown' for item in result['states']))

    def test_legacy_product_is_readable_without_optional_receipt_requirement(self):
        self.identity()
        self.product_cycle(1, contract=False)
        self.status()
        result = self.run_trace()
        self.assertEqual(result['official_receipt_contract'], 'unknown_or_legacy')
        self.assertEqual(result['official_receipts'], {'legacy_ingress_only': 1})
        self.assertEqual(self.run_trace(require_official_receipts=True)['official_receipts'], {'unverified': 1})

    def test_reader_gap_retires_existing_status_before_ttl(self):
        self.official(Flags=1 << 24, Fuel={'FuelMain': 2})
        self.append('system', 'reader_diagnostic', {'source': 'status', 'code': 'status_missing', 'after_revision': 1}, 1)
        result = self.run_trace()
        fuel = next(item for item in result['states'] if item['id'] == 'fuel.main')
        self.assertEqual((fuel['status'], fuel['value'], fuel['reason']), ('last_known', 2, 'status_missing'))

    def test_paired_shutdown_retires_state_before_independent_process_exit(self):
        self.identity()
        self.official(Flags=1 << 24, Fuel={'FuelMain': 2})
        shutdown, _ = self.official('journal', 'Shutdown', seconds=1)
        self.official(seconds=2, revision=2, Flags=0)
        result = self.run_trace()
        self.assertEqual(result['official_shutdown_seq'], shutdown['seq'])
        self.assertTrue(result['session_active'])
        self.assertIsNone(result['lifecycle_end'])
        self.assertEqual(result['rejections']['official_stream_awaiting_new_session'], 1)
        self.assertEqual(next(item for item in result['states'] if item['id'] == 'fuel.main')['status'], 'last_known')
        self.exit()
        self.assertIn('fuel.main', self.run_trace()['last_known_before_recorded_exit'])

    def test_delayed_shutdown_has_no_recorded_live_enrollment_time(self):
        self.official(seconds=5, Flags=1 << 24, Fuel={'FuelMain': 2})
        self.official('journal', 'Shutdown', seconds=7, timestamp=self.time.isoformat())
        self.official(seconds=8, revision=2, Flags=1 << 24, Fuel={'FuelMain': 3})
        result = self.run_trace()
        self.assertIsNone(result['official_shutdown_seq'])
        self.assertTrue(result['session_active'])
        self.assertTrue(result['official_boundary_uncertain'])
        self.assertEqual(result['rejections']['unverified_official_shutdown_boundary'], 1)
        self.assertEqual(result['diagnostics'][-1]['code'], 'delayed_journal_shutdown_unverified')
        fuel = next(item for item in result['states'] if item['id'] == 'fuel.main')
        self.assertEqual((fuel['status'], fuel['value'], fuel['reason']),
                         ('last_known', 2, 'delayed_journal_shutdown_unverified'))

    def test_product_stop_retires_state_and_resume_uses_new_recorded_reader(self):
        self.identity()
        self.product_cycle(1)
        self.official(Flags=1 << 24, Fuel={'FuelMain': 2})
        self.append('system', 'product_cycle_stopped', {'generation': 1, 'reason': 'requested'}, 1)
        self.official(seconds=1.5, revision=2, Flags=1 << 24, Fuel={'FuelMain': 3})
        stopped = self.run_trace()
        self.assertTrue(stopped['product_paused'])
        self.assertIsNone(stopped['lifecycle_end'])
        self.assertTrue(all(item['status'] == 'unknown' for item in stopped['states']))
        self.product_cycle(2, 2)
        self.official(seconds=3, reader='d' * 32, Flags=1 << 24, Fuel={'FuelMain': 4})
        result = self.run_trace()
        self.assertFalse(result['product_paused'])
        self.assertEqual(result['product_generation'], 2)
        fuel = next(item for item in result['states'] if item['id'] == 'fuel.main')
        self.assertEqual((fuel['status'], fuel['value']), ('current', 4))

    def test_product_final_state_exit_checks_count_generation_and_handle(self):
        self.identity()
        self.product_cycle(1)
        self.official(Flags=1 << 24, Fuel={'FuelMain': 2})
        proof = self.exit()['payload']
        self.rows.pop()
        state = {'mode': 'product', 'phase': 'closed', 'build_id': 'build', 'session_id': 'session', 'generation': 1,
                 'trace_path': str(self.trace), 'game': self.game, 'events': len(self.rows), 'product_running': False,
                 'game_still_running': False, 'game_exit': {**proof, 'method': 'owned_handle_wait'}}
        path = self.trace.parent / 'state.json'
        for change in ({'events': len(self.rows) + 1}, {'generation': 2}, {'game_exit': proof}):
            with self.subTest(change=change):
                path.write_text(json.dumps({**state, **change}), encoding='utf8')
                self.assertIsNone(self.run_trace(state_path=path)['lifecycle_end'])
        path.write_text(json.dumps(state), encoding='utf8')
        result = self.run_trace(state_path=path)
        self.assertFalse(result['session_active'])
        self.assertEqual(result['lifecycle_end']['reason'], 'recorded_final_state_exit')

    def test_disagreeing_exit_cannot_replace_the_first_boundary(self):
        self.identity()
        exit_row = self.exit()
        self.exit(exit_code=2)
        result = self.run_trace()
        self.assertEqual(result['lifecycle_end']['seq'], exit_row['seq'])
        self.assertEqual(result['lifecycle_end']['exit_code'], 0)
        self.assertEqual(result['diagnostics'][-1]['code'], 'conflicting_process_exit')


if __name__=='__main__': unittest.main()
