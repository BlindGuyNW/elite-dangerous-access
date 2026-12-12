import copy
import hashlib
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from elite_access.progress import ResearchProgress
from elite_access.protocol import Observation
from elite_access.trace import TraceStore


class ResearchProgressTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name).resolve()
        self.build = 'b' * 64
        self.game = {'pid': 42, 'creation': 100, 'path': str(self.project / 'game.exe')}
        self.transport = Mock()
        self.transport.speak.return_value = 0
        self.transport.braille.return_value = 0
        self.progress = ResearchProgress(self.project, self.build, self.game, self.transport, current_session_id='run')
        self.base = datetime(2026, 11, 3, 0, tzinfo=timezone.utc)

    def record(self, source, kind, payload, *, seq=1, session='run', when=None):
        return Observation(self.build, session, seq, (when or self.base).isoformat(), source, kind, payload).to_dict()

    def evidence(self, records):
        path = self.project / 'evidence.jsonl'
        path.write_text(''.join(json.dumps(item, ensure_ascii=False) + '\n' for item in records), encoding='utf-8')
        return path

    def native(self):
        return self.record('native', 'native_sample', {'pid': 42, 'creation_filetime': '100',
                                                      'build_id': self.build, 'bytes_hex': '726f6f7431', 'unspoken': '원시 문구'})

    def scenario(self, number):
        """Canonical synthetic session, with actual finalizer and hashed artifacts.

        No real game, process API, NVDA or product semantics are exercised.
        """
        from elite_access.scenario import finalize_cycle
        game = {**self.game, 'pid': 100 + number, 'creation': 1000 + number}
        session = f'cycle-{number}'
        began = self.base + timedelta(seconds=number * 20)
        directory = self.project / 'runtime' / 'sessions' / session
        directory.mkdir(parents=True)
        image = directory / 'fixture.jpg'
        image.write_bytes(b'fixture bytes, not an actual screenshot')
        artifact = {'path': str(image.relative_to(self.project)), 'bytes': image.stat().st_size,
                    'sha256': hashlib.sha256(image.read_bytes()).hexdigest()}
        command = f'{number:032x}'

        def visual(stage):
            return {'stage': stage, 'screen': 'fixture ' + stage, 'evidence': 'synthetic test only',
                    'observer': 'coordinator_direct_view', 'interpretation': 'coordinator_attested',
                    'coordinator_attested': True, 'product_source': False, 'artifact': artifact.copy()}

        def event(seq, source, kind, payload):
            return self.record(source, kind, payload, seq=seq, session=session, when=began + timedelta(seconds=seq - 1))
        exit_proof = {'identity': game, 'status': 'exited', 'running': False, 'signaled': True,
                      'handle_verified': True, 'method': 'verified_handle_wait', 'exit_code': 0}
        events = [event(1, 'system', 'launcher_observation', {'uia_verified': True}),
                  event(2, 'system', 'game_identified', {'identity': game, 'owned': True}),
                  event(3, 'visual', 'development_observation', visual('menu')),
                  event(4, 'visual', 'development_observation', visual('training')),
                  event(5, 'input', 'key_requested', {'id': command, 'key': 'Key_A'}),
                  event(6, 'input', 'key_delivered', {'command_id': command, 'game_response_verified': False}),
                  event(7, 'visual', 'development_observation', {
                      **visual('gameplay'), 'response_to': command, 'key_delivered_seq': 6, 'game_response_verified': True}),
                  event(8, 'system', 'process_exit_verified', {**exit_proof, 'expected': True}),
                  event(9, 'system', 'instrumentation_restored', {
                      'verified': True, 'mode': 'read_only_no_deployment', 'deployed_binaries': [],
                      'unexpected_additions': [], 'final_build_verified': True, 'executable_sha256': self.build})]
        refs = {'launcher': 1, 'menu': 3, 'training': 4, 'gameplay': 7, 'exit': 8, 'restoration': 9}
        with TraceStore(directory, self.build, session) as store:
            for row in events:
                store.append(row['source'], row['kind'], row['payload'], observed_at=row['observed_at'])
            trace_path = store.path
        state = {'build_id': self.build, 'session_id': session, 'session_directory': str(directory),
                 'trace_path': str(trace_path), 'game': game, 'game_owned': True, 'phase': 'closed',
                 'game_still_running': False, 'game_exit': exit_proof, 'exit_witness_closed': True,
                 'close_requested': True, 'final_build_verified': True, 'held_keys': [], 'input_in_flight': None,
                 'instrumentation_restored': True, 'accepting_commands': False, 'running': False,
                 'started_at': began.isoformat(), 'updated_at': (began + timedelta(seconds=9)).isoformat()}
        state_path = directory / 'state.json'
        state_path.write_text(json.dumps(state), encoding='utf-8')
        (directory / 'config.json').write_text(json.dumps({'observe_existing': False}), encoding='utf-8')
        finalized = finalize_cycle(trace_path, state_path, stage_evidence=refs,
                                   coordinator_attested=True, project_root=self.project)
        self.assertTrue(finalized['valid'], finalized.get('errors'))
        events.append(finalized['result_record'])
        return game, events

    def test_native_bytes_cannot_certify_scenarios(self):
        path = self.evidence([self.native()])
        for milestone in ('scenario_pass', 'three_scenarios', 'official_state'):
            with self.assertRaises(ValueError):
                self.progress.announce(milestone, path)
        self.transport.speak.assert_not_called()

    def test_fixed_research_channel_deduplicates_without_speaking_raw_bytes(self):
        path = self.evidence([self.native()])
        first = self.progress.announce('object_names', path)
        second = self.progress.announce('object_names', path)
        self.assertTrue(first['announced'])
        self.assertEqual(first['channel'], 'research_progress')
        self.assertFalse(first['evidence']['product_semantics'])
        self.assertEqual(first['evidence']['interpretation'], 'coordinator_attested')
        self.assertNotIn('원시 문구', first['text'])
        self.assertFalse(second['announced'])
        self.transport.speak.assert_called_once()

    def test_other_process_or_fixture_is_not_internal_progress(self):
        old = self.native()
        old['payload']['creation_filetime'] = '99'
        fixture = self.native()
        fixture['source'] = 'fixture'
        for item in (old, fixture):
            with self.assertRaises(ValueError):
                self.progress.announce('object_names', self.evidence([item]))

    def test_announced_evidence_is_preserved_when_source_trace_grows(self):
        original = self.evidence([self.native()])
        initial = original.read_bytes()
        result = self.progress.announce('object_names', original)
        with original.open('ab') as stream:
            stream.write(b'{}\n')
        frozen = Path(result['evidence']['path'])
        self.assertEqual(frozen.read_bytes(), initial)
        self.assertEqual(result['evidence']['bytes'], len(initial))
        self.assertEqual(result['evidence']['sha256'], hashlib.sha256(initial).hexdigest())
        self.assertEqual(result['evidence']['source_path'], str(original.resolve()))

    def test_official_state_needs_the_current_game_session_link(self):
        status = self.record('status', 'Status', {'event': 'Status', 'timestamp': self.base.isoformat()}, seq=2, session='old-session')
        identity = self.record('system', 'game_identified', {'identity': self.game, 'owned': False})
        with self.assertRaises(ValueError):
            self.progress.announce('official_state', self.evidence([identity, status]))
        status['session_id'] = 'run'
        result = self.progress.announce('official_state', self.evidence([identity, status]))
        self.assertTrue(result['announced'])

    def test_same_game_from_a_previous_worker_session_does_not_claim_current_connection(self):
        identity = self.record('system', 'game_identified', {'identity': self.game, 'owned': False}, session='previous-worker')
        status = self.record('status', 'Status', {'event': 'Status', 'timestamp': self.base.isoformat()}, seq=2, session='previous-worker')
        with self.assertRaises(ValueError):
            self.progress.announce('official_state', self.evidence([identity, status]))
        self.transport.speak.assert_not_called()

    def test_standalone_progress_infers_only_matching_active_session(self):
        active = self.project / 'runtime/active.json'
        active.parent.mkdir()
        active.write_text(json.dumps({'session_id': 'run', 'build_id': self.build, 'game': self.game}), encoding='utf-8')
        progress = ResearchProgress(self.project, self.build, self.game, self.transport)
        identity = self.record('system', 'game_identified', {'identity': self.game, 'owned': False})
        status = self.record('status', 'Status', {'event': 'Status', 'timestamp': self.base.isoformat()}, seq=2)
        result = progress.announce('official_state', self.evidence([identity, status]))
        self.assertTrue(result['announced'])
        self.assertEqual(result['evidence']['current_session_id'], 'run')

    def test_scenario_result_from_a_previous_worker_session_is_rejected(self):
        game, cycle = self.scenario(1)
        progress = ResearchProgress(self.project, self.build, game, self.transport, current_session_id='new-worker')
        with self.assertRaises(ValueError):
            progress.announce('scenario_pass', self.evidence(cycle), 'runner')

    def test_one_result_or_duplicate_cycle_does_not_count_as_three(self):
        game, cycle = self.scenario(1)
        progress = ResearchProgress(self.project, self.build, game, self.transport)
        for records in (cycle, cycle * 3):
            with self.assertRaises(ValueError):
                progress.announce('three_scenarios', self.evidence(records), 'runner')
        self.transport.speak.assert_not_called()

    def test_three_distinct_completed_cycles_are_accepted(self):
        records = []
        for number in range(1, 4):
            game, cycle = self.scenario(number)
            records.extend(cycle)
        records.reverse()  # Supplied list order is not the order of actual cycles.
        result = ResearchProgress(self.project, self.build, game, self.transport,
                                  current_session_id='cycle-3').announce('three_scenarios', self.evidence(records), 'runner')
        self.assertTrue(result['announced'])
        self.assertEqual(result['evidence']['matching_records'], 3)
        self.assertEqual(result['evidence']['scenario_verification'], 'canonical_finalized_sessions_rechecked')
        self.assertEqual(len(result['evidence']['cycles']), 3)

    def test_failure_between_successes_breaks_the_consecutive_count(self):
        records = []
        for number in (1, 3, 4):
            game, cycle = self.scenario(number)
            records.append(cycle[-1])
        failed = self.project / 'runtime' / 'sessions' / 'failed-between'
        failed.mkdir()
        (failed / 'state.json').write_text(json.dumps({
            'build_id': self.build, 'session_id': failed.name, 'phase': 'failed', 'game_owned': True,
            'started_at': (self.base + timedelta(seconds=40)).isoformat(), 'last_error': 'fixture failed attempt',
        }), encoding='utf-8')
        with self.assertRaises(ValueError):
            ResearchProgress(self.project, self.build, game, self.transport,
                             current_session_id='cycle-4').announce('three_scenarios', self.evidence(records), 'runner')
        self.transport.speak.assert_not_called()

    def test_input_request_or_missing_stage_cannot_complete_a_scenario(self):
        game, cycle = self.scenario(1)
        progress = ResearchProgress(self.project, self.build, game, self.transport, current_session_id='cycle-1')
        changed = self.rewrite_finalized(1, mutate=lambda rows: rows[5].update(kind='key_requested'))
        with self.assertRaises(ValueError):
            progress.announce('scenario_pass', self.evidence([changed]), 'runner')
        changed = copy.deepcopy(cycle[-1])
        del changed['payload']['stage_evidence']['restoration']
        with self.assertRaises(ValueError):
            progress.announce('scenario_pass', self.evidence([changed]), 'runner')
        self.transport.speak.assert_not_called()

    def rewrite_finalized(self, number, *, mutate=None, state_change=None):
        """Update fingerprints too: semantic rejection must not rely on hashes alone."""
        directory = self.project / 'runtime' / 'sessions' / f'cycle-{number}'
        path = directory / directory.name / 'observations.jsonl'
        rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
        if mutate:
            mutate(rows)
        manifest = rows[-1]['payload']['validation']
        if state_change:
            state_path = directory / 'state.json'
            state = json.loads(state_path.read_text(encoding='utf-8'))
            state_change(state)
            state_raw = json.dumps(state, ensure_ascii=False).encode('utf-8')
            state_path.write_bytes(state_raw)
            manifest['closed_state'].update(sha256=hashlib.sha256(state_raw).hexdigest(), bytes=len(state_raw))
        encode = lambda row: (json.dumps(row, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')
        prefix = b''.join(encode(row) for row in rows[:-1])
        manifest['trace_prefix'].update(sha256=hashlib.sha256(prefix).hexdigest(), bytes=len(prefix), records=len(rows) - 1)
        path.write_bytes(prefix + encode(rows[-1]))
        return rows[-1]

    def test_validator_label_without_canonical_finalization_is_rejected(self):
        result = self.record('system', 'scenario_result', {
            'scenario_id': 'launcher_training_cycle', 'outcome': 'pass', 'evidence_type': 'runtime',
            'validator': 'scenario_v2', 'game': self.game, 'started_at': self.base.isoformat(),
            'ended_at': self.base.isoformat(),
        })
        with self.assertRaises(ValueError):
            self.progress.announce('scenario_pass', self.evidence([result]), 'runner')
        self.transport.speak.assert_not_called()

    def test_exit_requires_signal_code_zero_expected_and_matching_owned_state(self):
        changes = ({'signaled': False}, {'exit_code': 259}, {'exit_code': 0xc0000005},
                   {'expected': False}, {'handle_verified': False}, {'running': None})
        for number, change in enumerate(changes, 1):
            game, _ = self.scenario(number)
            changed = self.rewrite_finalized(number, mutate=lambda rows: rows[7]['payload'].update(change))
            with self.subTest(change=change), self.assertRaises(ValueError):
                ResearchProgress(self.project, self.build, game, self.transport,
                                 current_session_id=f'cycle-{number}').announce('scenario_pass', self.evidence([changed]), 'runner')
        self.transport.speak.assert_not_called()

    def test_matching_hashes_do_not_override_invalid_closed_state_or_stage_order(self):
        game, _ = self.scenario(1)
        changed = self.rewrite_finalized(1, state_change=lambda state: state.update(game_owned=False))
        with self.assertRaises(ValueError):
            ResearchProgress(self.project, self.build, game, self.transport,
                             current_session_id='cycle-1').announce('scenario_pass', self.evidence([changed]), 'runner')
        game, _ = self.scenario(2)
        changed = self.rewrite_finalized(2, mutate=lambda rows: rows[-1]['payload']['stage_evidence'].update(gameplay=3))
        with self.assertRaises(ValueError):
            ResearchProgress(self.project, self.build, game, self.transport,
                             current_session_id='cycle-2').announce('scenario_pass', self.evidence([changed]), 'runner')
        self.transport.speak.assert_not_called()

    def test_changed_or_missing_artifact_prevents_announcement(self):
        for number, remove in ((1, False), (2, True)):
            game, cycle = self.scenario(number)
            artifact = self.project / 'runtime' / 'sessions' / f'cycle-{number}' / 'fixture.jpg'
            if remove:
                artifact.unlink()
            else:
                artifact.write_bytes(b'different fixture bytes')
            with self.subTest(remove=remove), self.assertRaises(ValueError):
                ResearchProgress(self.project, self.build, game, self.transport,
                                 current_session_id=f'cycle-{number}').announce('scenario_pass', self.evidence([cycle[-1]]), 'runner')
        self.transport.speak.assert_not_called()

    def test_incomplete_trace_and_edited_result_are_rejected(self):
        game, cycle = self.scenario(1)
        trace = self.project / 'runtime' / 'sessions' / 'cycle-1' / 'cycle-1' / 'observations.jsonl'
        with trace.open('ab') as stream:
            stream.write(b'{"incomplete":')
        with self.assertRaises(ValueError):
            ResearchProgress(self.project, self.build, game, self.transport,
                             current_session_id='cycle-1').announce('scenario_pass', self.evidence([cycle[-1]]), 'runner')
        game, cycle = self.scenario(2)
        changed = copy.deepcopy(cycle[-1])
        changed['payload']['validator'] = 'untrusted-name'
        with self.assertRaises(ValueError):
            ResearchProgress(self.project, self.build, game, self.transport,
                             current_session_id='cycle-2').announce('scenario_pass', self.evidence([changed]), 'runner')
        self.transport.speak.assert_not_called()

    def test_scenario_needs_a_verified_current_session_even_if_game_matches(self):
        game, cycle = self.scenario(1)
        with self.assertRaises(ValueError):
            ResearchProgress(self.project, self.build, game, self.transport).announce('scenario_pass', self.evidence([cycle[-1]]), 'runner')
        self.transport.speak.assert_not_called()

    def test_final_result_only_input_is_accepted_after_authoritative_recheck(self):
        game, cycle = self.scenario(1)
        result = ResearchProgress(self.project, self.build, game, self.transport,
                                  current_session_id='cycle-1').announce('scenario_pass', self.evidence([cycle[-1]]), 'runner')
        self.assertTrue(result['announced'])
        self.assertEqual(result['evidence']['cycles'][0]['result_seq'], cycle[-1]['seq'])

    def test_original_prefix_hash_is_rechecked(self):
        game, cycle = self.scenario(1)
        trace = self.project / 'runtime' / 'sessions' / 'cycle-1' / 'cycle-1' / 'observations.jsonl'
        raw = trace.read_bytes()
        trace.write_bytes(raw.replace(b'Key_A', b'Key_B', 1))
        with self.assertRaises(ValueError):
            ResearchProgress(self.project, self.build, game, self.transport,
                             current_session_id='cycle-1').announce('scenario_pass', self.evidence([cycle[-1]]), 'runner')
        self.transport.speak.assert_not_called()

    def test_closed_state_hash_and_terminal_result_position_are_rechecked(self):
        game, cycle = self.scenario(1)
        state_path = self.project / 'runtime' / 'sessions' / 'cycle-1' / 'state.json'
        state = json.loads(state_path.read_text(encoding='utf-8'))
        state['extra_after_finalization'] = 'fixture edit'
        state_path.write_text(json.dumps(state), encoding='utf-8')
        with self.assertRaises(ValueError):
            ResearchProgress(self.project, self.build, game, self.transport,
                             current_session_id='cycle-1').announce('scenario_pass', self.evidence([cycle[-1]]), 'runner')
        game, cycle = self.scenario(2)
        trace = self.project / 'runtime' / 'sessions' / 'cycle-2' / 'cycle-2' / 'observations.jsonl'
        extra = self.record('system', 'worker_error', {'error': 'fixture late failure'},
                            seq=cycle[-1]['seq'] + 1, session='cycle-2', when=datetime.now(timezone.utc))
        with trace.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(extra) + '\n')
        with self.assertRaises(ValueError):
            ResearchProgress(self.project, self.build, game, self.transport,
                             current_session_id='cycle-2').announce('scenario_pass', self.evidence([cycle[-1]]), 'runner')
        self.transport.speak.assert_not_called()

    def test_unavailable_transport_does_not_record_as_announced(self):
        result = ResearchProgress(self.project, self.build, self.game, None).announce('object_names', self.evidence([self.native()]))
        self.assertFalse(result['announced'])
        self.assertFalse((self.project / 'runtime/progress.json').exists())


if __name__ == '__main__':
    unittest.main()
