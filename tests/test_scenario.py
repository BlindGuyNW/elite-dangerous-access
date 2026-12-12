"""Synthetic validator tests only; none represents an actual game trial."""
import copy
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from elite_access.protocol import Observation
from elite_access.scenario import finalize_cycle, main, report_session, validate_cycle, verify_finalized_cycle
from elite_access.trace import FileLease, replay


class ScenarioTests(unittest.TestCase):
    def setUp(self):
        self.build, self.session = 'b' * 64, 'synthetic-validator-fixture'
        self.game = {'pid': 42, 'creation': 123456, 'path': 'C:/fixture/game.exe'}
        self.base = datetime(2026, 11, 3, tzinfo=timezone.utc)
        self.command = 'a' * 32
        self.exit_proof = {'identity': self.game, 'status': 'exited', 'running': False,
                           'method': 'verified_handle_wait', 'handle_verified': True,
                           'signaled': True, 'exit_code': 0}
        self.state = {'build_id': self.build, 'session_id': self.session, 'game': self.game,
                      'phase': 'closed', 'game_owned': True, 'game_still_running': False,
                      'close_requested': True, 'exit_witness_closed': True, 'game_exit': self.exit_proof,
                      'final_build_verified': True, 'held_keys': [], 'input_in_flight': None}
        self.refs = {'launcher': 1, 'menu': 3, 'training': 4, 'gameplay': 7, 'exit': 8, 'restoration': 9}
        self.rows = [
            self.event(1, 'system', 'launcher_observation', {'uia_verified': True}),
            self.event(2, 'system', 'game_identified', {'identity': self.game, 'owned': True}),
            self.event(3, 'visual', 'development_observation', self.visual('menu')),
            self.event(4, 'visual', 'development_observation', self.visual('training')),
            self.event(5, 'input', 'key_requested', {'id': self.command, 'key': 'W'}),
            self.event(6, 'input', 'key_delivered', {'command_id': self.command, 'game_response_verified': False}),
            self.event(7, 'visual', 'development_observation', {
                **self.visual('gameplay'), 'game_response_verified': True,
                'key_delivered_seq': 6, 'response_to': self.command}),
            self.event(8, 'system', 'process_exit_verified', {**self.exit_proof, 'expected': True}),
            self.event(9, 'system', 'instrumentation_restored', {'verified': True}),
        ]

    def event(self, seq, source, kind, payload):
        return Observation(self.build, self.session, seq, (self.base + timedelta(seconds=seq)).isoformat(),
                           source, kind, payload).to_dict()

    @staticmethod
    def visual(stage):
        return {'stage': stage, 'screen': 'synthetic ' + stage, 'evidence': 'fixture assertion only',
                'observer': 'coordinator_direct_view', 'interpretation': 'coordinator_attested',
                'product_source': False,
                'artifact': {'path': 'runtime/fixture.jpg', 'sha256': 'c' * 64, 'bytes': 17}}

    def validate(self, rows=None, state=None, refs=None, **options):
        return validate_cycle(self.rows if rows is None else rows,
                              closed_state=self.state if state is None else state,
                              stage_evidence=self.refs if refs is None else refs,
                              coordinator_attested=options.get('coordinator_attested', True))

    def assert_failed(self, report, code=None):
        self.assertFalse(report['valid'])
        self.assertEqual(report['outcome'], 'fail')
        self.assertEqual(report['result_payload']['outcome'], 'fail')
        if code:
            self.assertIn(code, {error['code'] for error in report['errors']})

    def test_valid_metadata_report_is_read_only_and_does_not_claim_file_verification(self):
        originals = copy.deepcopy((self.rows, self.state, self.refs))
        result = self.validate()
        self.assertTrue(result['valid'], result['errors'])
        self.assertEqual((self.rows, self.state, self.refs), originals)
        self.assertEqual(result['interpretation'], 'coordinator_attested')
        self.assertFalse(result['authenticates_observations'])
        self.assertFalse(result['artifact_hashes_rechecked'])
        self.assertFalse(result['product_semantics'])
        self.assertEqual(result['result_payload']['game'], self.game)
        self.assertEqual(result['result_payload']['validator'], 'scenario_v2')
        self.assertNotIn('result_record', result)

    def test_six_unique_ordered_stages_are_required(self):
        missing = {key: value for key, value in self.refs.items() if key != 'training'}
        swapped = {**self.refs, 'menu': 4, 'training': 3}
        duplicate = {**self.refs, 'gameplay': 4}
        for refs in (missing, swapped, duplicate, {**self.refs, 'launcher': True}):
            with self.subTest(refs=refs):
                self.assert_failed(self.validate(refs=refs))
        rows = copy.deepcopy(self.rows)
        rows[3]['observed_at'] = self.rows[0]['observed_at']
        self.assert_failed(self.validate(rows), 'stage_order_invalid')

    def test_input_or_fixture_cannot_replace_completed_observation(self):
        for source, kind in [('input', 'key_requested'), ('input', 'key_delivered'), ('fixture', 'development_observation')]:
            rows = copy.deepcopy(self.rows)
            rows[6].update(source=source, kind=kind)
            with self.subTest(source=source, kind=kind):
                self.assert_failed(self.validate(rows), 'stage_observation_invalid')

    def test_game_response_requires_delivery_and_matching_prior_request(self):
        changes = [({'game_response_verified': False}, None), ({'key_delivered_seq': 5}, None),
                   ({'key_delivered_seq': 3}, None), ({'response_to': 'another-command'}, None),
                   ({}, 'key_not_delivered')]
        for body, kind in changes:
            rows = copy.deepcopy(self.rows)
            rows[6]['payload'].update(body)
            if kind:
                rows[5]['kind'] = kind
            self.assert_failed(self.validate(rows))
        rows = copy.deepcopy(self.rows)
        rows[4]['payload']['id'] = 'other'
        self.assert_failed(self.validate(rows), 'delivered_key_request_missing_or_ambiguous')
        rows = copy.deepcopy(self.rows)
        rows[5]['observed_at'] = self.rows[7]['observed_at']
        self.assert_failed(self.validate(rows), 'game_response_time_invalid')
        rows = [*self.rows, self.event(10, 'input', 'key_delivered', {'command_id': self.command})]
        self.assert_failed(self.validate(rows), 'game_response_delivery_ambiguous')
        rows = copy.deepcopy(self.rows)
        rows[4]['observed_at'] = self.rows[2]['observed_at']
        self.assert_failed(self.validate(rows), 'delivered_key_request_missing_or_ambiguous')

    def test_closed_owned_identity_and_final_build_are_required(self):
        changes = [{'phase': 'observing'}, {'game_owned': False}, {'game_still_running': True},
                   {'final_build_verified': False}, {'held_keys': ['W']}, {'input_in_flight': {'key': 'W'}},
                   {'last_error': 'failed'}, {'running': True}, {'accepting_commands': True},
                   {'close_requested': False}, {'exit_witness_closed': False}, {'game_exit': None},
                   {'exit_verification_error': 'unconfirmed'},
                   {'game': {**self.game, 'pid': True}}]
        for changed in changes:
            with self.subTest(changed=changed):
                self.assert_failed(self.validate(state={**self.state, **changed}))
        rows = copy.deepcopy(self.rows)
        rows[1]['payload']['owned'] = False
        self.assert_failed(self.validate(rows), 'owned_game_identity_mismatch')
        rows = copy.deepcopy(self.rows)
        rows[1]['payload']['identity']['creation'] -= 1
        self.assert_failed(self.validate(rows), 'owned_game_identity_mismatch')
        self.assert_failed(self.validate(coordinator_attested=False), 'coordinator_attestation_required')

    def test_exit_requires_verified_signaled_handle_zero_code_and_expected_close(self):
        for body in ({'running': True}, {'identity': {**self.game, 'creation': 999}}, {'identity': None},
                     {'signaled': False}, {'signaled': None}, {'handle_verified': False},
                     {'exit_code': 1}, {'exit_code': False}, {'exit_code': None},
                     {'method': 'pid_absent'}, {'status': 'unknown'}, {'expected': False}):
            rows = copy.deepcopy(self.rows)
            rows[7]['payload'].update(body)
            self.assert_failed(self.validate(rows), 'stage_observation_invalid')
        rows = copy.deepcopy(self.rows)
        rows[7].update(kind='game_exited', payload={'expected': True})
        self.assert_failed(self.validate(rows), 'stage_observation_invalid')
        rows[7]['payload'].update(running=False, identity=self.game)
        self.assert_failed(self.validate(rows), 'stage_observation_invalid')
        rows = copy.deepcopy(self.rows)
        rows[8]['payload']['verified'] = False
        self.assert_failed(self.validate(rows), 'stage_observation_invalid')
        state = copy.deepcopy(self.state)
        state['game_exit']['exit_code'] = 2
        self.assert_failed(self.validate(state=state), 'normal_owned_exit_not_verified')

    def test_failure_anywhere_in_session_cannot_be_hidden_by_stage_selection(self):
        for kind in ('worker_error', 'build_update', 'build_changed', 'build_mismatch'):
            rows = [*self.rows, self.event(10, 'system', kind, {'error': 'synthetic'})]
            self.assert_failed(self.validate(rows), 'session_failure_recorded')
        rows = copy.deepcopy(self.rows)
        rows[4]['build_id'] = 'd' * 64
        self.assert_failed(self.validate(rows), 'trace_build_or_session_mismatch')
        repeated = [*self.rows, self.event(10, 'system', 'scenario_result', self.validate()['result_payload'])]
        self.assert_failed(self.validate(repeated), 'session_already_has_scenario_result')

    def test_visual_attestation_and_artifact_metadata_are_checked_without_reading_image(self):
        changes = [{'stage': 'menu'}, {'observer': 'automatic_classifier'}, {'product_source': True},
                   {'evidence': ''}, {'artifact': None},
                   {'artifact': {'path': '../outside.jpg', 'sha256': 'c' * 64, 'bytes': 12}},
                   {'artifact': {'path': 'runtime/a.jpg', 'sha256': 'bad', 'bytes': 12}}]
        for changed in changes:
            rows = copy.deepcopy(self.rows)
            rows[6]['payload'].update(changed)
            self.assert_failed(self.validate(rows), 'stage_observation_invalid')

    def test_official_and_native_sources_still_need_identity_and_response_link(self):
        rows = copy.deepcopy(self.rows)
        rows[2].update(source='native', kind='native_sample', payload={
            'pid': 42, 'creation_filetime': '123456', 'build_id': self.build,
            'bytes_hex': '0001', 'size': 2, 'double_read_equal': True})
        rows[3].update(source='journal', kind='Location', payload={'event': 'Location'})
        rows[6].update(source='status', kind='Status', payload={
            'event': 'Status', 'game_response_verified': True, 'key_delivered_seq': 6,
            'response_to': self.command})
        self.assertTrue(self.validate(rows)['valid'])
        rows[2]['payload']['creation_filetime'] = '100'
        self.assert_failed(self.validate(rows), 'stage_observation_invalid')
        rows[2]['payload']['build_id'] = 'wrong'
        self.assert_failed(self.validate(rows), 'native_build_mismatch')

    def test_gaps_duplicate_mixed_session_and_invalid_envelopes_are_rejected(self):
        rows = copy.deepcopy(self.rows)
        rows[4]['seq'] = 4
        self.assert_failed(self.validate(rows), 'trace_not_contiguous')
        rows = copy.deepcopy(self.rows)
        rows[4]['session_id'] = 'other'
        self.assert_failed(self.validate(rows), 'trace_build_or_session_mismatch')
        rows = copy.deepcopy(self.rows)
        rows[3]['payload'] = None
        self.assert_failed(self.validate(rows), 'invalid_observation')

    @staticmethod
    def write_rows(path, rows):
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')

    @contextmanager
    def disk_fixture(self):
        """Files use the worker layout; image bytes are deliberately not an image."""
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory).resolve()
            session = project / 'runtime' / 'sessions' / self.session
            trace = session / self.session / 'observations.jsonl'
            trace.parent.mkdir(parents=True)
            image = project / 'runtime' / 'fixture.jpg'
            image.write_bytes(b'synthetic bytes: never decoded as an image')
            artifact = {'path': 'runtime/fixture.jpg', 'bytes': image.stat().st_size,
                        'sha256': hashlib.sha256(image.read_bytes()).hexdigest()}
            rows = copy.deepcopy(self.rows)
            for row in rows:
                if row['source'] == 'visual':
                    row['payload']['artifact'] = artifact.copy()
            self.write_rows(trace, rows)
            state = session / 'state.json'
            state_body = {**copy.deepcopy(self.state), 'session_directory': str(session), 'trace_path': str(trace)}
            state.write_text(json.dumps(state_body), encoding='utf-8')
            stages = project / 'stages.json'
            stages.write_text(json.dumps(self.refs), encoding='utf-8')
            yield {'project': project, 'session': session, 'trace': trace, 'state': state, 'image': image,
                   'stages': stages, 'rows': rows, 'state_body': state_body}

    def disk_report(self, files):
        return report_session(files['trace'], files['state'], stage_evidence=self.refs,
                              coordinator_attested=True, project_root=files['project'])

    def finalize(self, files):
        return finalize_cycle(files['trace'], files['state'], stage_evidence=self.refs,
                              coordinator_attested=True, project_root=files['project'])

    def verify(self, files, **options):
        return verify_finalized_cycle(files['trace'], files['state'], project_root=files['project'], **options)

    def test_file_report_and_cli_never_modify_originals_or_append_results(self):
        with self.disk_fixture() as files:
            project, trace = files['project'], files['trace']
            before = {p.relative_to(project): p.read_bytes() for p in project.rglob('*') if p.is_file()}
            result = self.disk_report(files)
            self.assertTrue(result['valid'], result['errors'])
            self.assertTrue(result['artifact_hashes_rechecked'])
            self.assertEqual([check['seq'] for check in result['artifact_checks']], [3, 4, 7])
            self.assertEqual(result['finalization_manifest']['trace_prefix']['records'], 9)
            stdout = io.StringIO()
            with patch('sys.stdout', stdout):
                code = main([str(trace), '--state', str(files['state']), '--stages',
                             str(files['stages']), '--attest-coordinator'])
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(stdout.getvalue())['valid'])
            self.assertEqual({p.relative_to(project): p.read_bytes() for p in project.rglob('*') if p.is_file()}, before)
            with trace.open('ab') as stream:
                stream.write(b'{"incomplete":')
            truncated = self.disk_report(files)
            self.assert_failed(truncated, 'trace_incomplete')
            self.assertTrue(trace.read_bytes().endswith(b'{"incomplete":'))

    def test_missing_changed_size_or_hash_of_declared_artifact_is_rejected(self):
        for change in ('missing', 'size', 'hash'):
            with self.subTest(change=change), self.disk_fixture() as files:
                if change == 'missing':
                    files['image'].unlink()
                elif change == 'size':
                    files['image'].write_bytes(b'short')
                else:
                    raw = files['image'].read_bytes()
                    files['image'].write_bytes(b'X' + raw[1:])
                result = self.disk_report(files)
                self.assert_failed(result, 'visual_artifact_verification_failed')
                self.assertFalse(result['artifact_hashes_rechecked'])
                before = files['trace'].read_bytes()
                self.assertFalse(self.finalize(files)['recorded'])
                self.assertEqual(files['trace'].read_bytes(), before)

    def test_unselected_visual_artifacts_are_also_verified(self):
        with self.disk_fixture() as files:
            extra = self.visual('menu')
            extra['artifact']['path'] = 'runtime/missing.jpg'
            self.write_rows(files['trace'], [*files['rows'], self.event(10, 'visual', 'development_observation', extra)])
            self.assert_failed(self.disk_report(files), 'visual_artifact_verification_failed')

    def test_state_must_explicitly_bind_the_canonical_project_session_and_trace(self):
        for change in ({'session_directory': 'relative'}, {'session_id': '../other'}, {'trace_path': 'missing.jsonl'}):
            with self.subTest(change=change), self.disk_fixture() as files:
                files['state'].write_text(json.dumps({**files['state_body'], **change}), encoding='utf-8')
                result = self.finalize(files)
                self.assert_failed(result, 'finalization_input_or_guard_failed')
                self.assertFalse(result['recorded'])
                self.assertEqual(len(replay(files['trace']).records), 9)

    @unittest.skipUnless(os.name == 'nt', 'Windows mandatory sharing protection')
    def test_report_and_append_hold_trace_state_and_artifact_against_writes(self):
        with self.disk_fixture() as files:
            from elite_access.scenario import _append_result as original_append
            checks = []

            def denied_writes():
                for name in ('trace', 'state', 'image'):
                    with self.assertRaises(OSError):
                        with files[name].open('ab') as stream:
                            stream.write(b'changed')
                    checks.append(name)

            def inspect_then_try_write(path):
                result = replay(path)
                # Image handles are opened later in report_session; state and
                # trace are already guarded here.
                for name in ('trace', 'state'):
                    with self.assertRaises(OSError):
                        files[name].write_bytes(b'changed')
                return result

            with patch('elite_access.scenario.replay', side_effect=inspect_then_try_write):
                self.assertTrue(self.disk_report(files)['valid'])

            def append_with_competing_writes(stream, record):
                denied_writes()
                original_append(stream, record)

            with patch('elite_access.scenario._append_result', side_effect=append_with_competing_writes):
                result = self.finalize(files)
            self.assertTrue(result['valid'], result['errors'])
            self.assertEqual(checks, ['trace', 'state', 'image'])

    def test_advisory_platform_change_during_report_is_not_a_complete_snapshot(self):
        with self.disk_fixture() as files:
            @contextmanager
            def ordinary_read(path):
                with Path(path).open('rb') as stream:
                    yield stream

            def append_after_read(path):
                result = replay(path)
                with Path(path).open('ab') as stream:
                    stream.write(json.dumps(self.event(10, 'system', 'worker_error', {})).encode() + b'\n')
                return result

            with patch('elite_access.scenario.locked_binary', ordinary_read), \
                    patch('elite_access.scenario.replay', side_effect=append_after_read):
                result = self.disk_report(files)
            self.assert_failed(result, 'session_files_changed_during_read')

    def test_finalize_once_records_hashes_and_rebuilds_only_derived_index(self):
        with self.disk_fixture() as files:
            before = files['trace'].read_bytes()
            result = self.finalize(files)
            self.assertTrue(result['valid'], result['errors'])
            self.assertTrue(result['recorded'])
            self.assertTrue(result['index_synchronized'])
            self.assertEqual(files['trace'].read_bytes()[:len(before)], before)
            record = result['result_record']
            self.assertEqual((record['seq'], record['source'], record['kind']), (10, 'system', 'scenario_result'))
            self.assertEqual(result['finalization_manifest'], record['payload']['validation'])
            self.assertEqual(result['finalization_manifest']['trace_prefix']['sha256'], hashlib.sha256(before).hexdigest())
            self.assertEqual(result['finalization_manifest']['closed_state']['sha256'],
                             hashlib.sha256(files['state'].read_bytes()).hexdigest())
            with closing(sqlite3.connect(files['trace'].parent / 'index.sqlite3')) as connection:
                self.assertEqual(connection.execute('select count(*) from observations').fetchone()[0], 10)
            verified = self.verify(files, expected_result_seq=10)
            self.assertTrue(verified['valid'], verified['errors'])
            self.assertEqual(verified['result_record'], record)
            self.assertNotIn('recorded', verified)
            finalized_bytes = files['trace'].read_bytes()
            again = self.finalize(files)
            self.assert_failed(again, 'session_already_has_scenario_result')
            self.assertFalse(again['recorded'])
            self.assertEqual(files['trace'].read_bytes(), finalized_bytes)

    def test_worker_start_and_trace_writer_leases_prevent_finalization(self):
        for lease in ('coordinator', 'start', 'writer'):
            with self.subTest(lease=lease), self.disk_fixture() as files:
                path = (files['trace'].parent / '.writer.lock' if lease == 'writer'
                        else files['project'] / 'runtime' / (lease + '.lock'))
                before = files['trace'].read_bytes()
                with FileLease(path):
                    result = self.finalize(files)
                self.assert_failed(result, 'session_writer_busy')
                self.assertFalse(result['recorded'])
                self.assertEqual(files['trace'].read_bytes(), before)

    def test_active_state_and_incomplete_trace_are_never_finalized(self):
        for problem in ('active', 'incomplete'):
            with self.subTest(problem=problem), self.disk_fixture() as files:
                if problem == 'active':
                    files['state'].write_text(json.dumps({**files['state_body'], 'phase': 'observing'}), encoding='utf-8')
                else:
                    with files['trace'].open('ab') as stream:
                        stream.write(b'{"incomplete":')
                before = files['trace'].read_bytes()
                self.assertFalse(self.finalize(files)['recorded'])
                self.assertEqual(files['trace'].read_bytes(), before)

    def test_changed_validation_before_append_is_rejected(self):
        with self.disk_fixture() as files:
            from elite_access.scenario import _inspect_session as original_inspect
            calls = 0

            def changed_report(*args, **kwargs):
                nonlocal calls
                result = original_inspect(*args, **kwargs)
                calls += 1
                if calls == 2:
                    result['result_payload']['validation']['closed_state']['sha256'] = '0' * 64
                return result

            before = files['trace'].read_bytes()
            with patch('elite_access.scenario._inspect_session', side_effect=changed_report):
                result = self.finalize(files)
            self.assert_failed(result, 'evidence_changed_before_append')
            self.assertFalse(result['recorded'])
            self.assertEqual(files['trace'].read_bytes(), before)

    def test_failed_fsync_after_complete_append_does_not_allow_a_second_result(self):
        with self.disk_fixture() as files:
            from elite_access.scenario import _append_result as original_append

            def write_then_fail(stream, record):
                original_append(stream, record)
                raise OSError('synthetic durability failure after write')

            with patch('elite_access.scenario._append_result', side_effect=write_then_fail):
                result = self.finalize(files)
            self.assert_failed(result, 'result_append_unconfirmed')
            self.assertIsNone(result['recorded'])
            before = files['trace'].read_bytes()
            self.assertFalse(self.finalize(files)['recorded'])
            self.assertEqual(files['trace'].read_bytes(), before)
            self.assertEqual(sum(row['kind'] == 'scenario_result' for row in replay(files['trace'])), 1)

    def test_index_failure_does_not_erase_or_duplicate_committed_jsonl(self):
        with self.disk_fixture() as files:
            with patch('elite_access.scenario.TraceStore', side_effect=sqlite3.DatabaseError('fixture index failure')):
                result = self.finalize(files)
            self.assertTrue(result['valid'], result['errors'])
            self.assertTrue(result['recorded'])
            self.assertFalse(result['index_synchronized'])
            self.assertTrue(self.verify(files)['valid'])
            self.assertFalse(self.finalize(files)['recorded'])

    def test_finalized_state_prefix_image_and_result_are_revalidated(self):
        for change in ('state', 'prefix', 'image', 'result', 'sequence'):
            with self.subTest(change=change), self.disk_fixture() as files:
                self.assertTrue(self.finalize(files)['valid'])
                if change == 'state':
                    files['state'].write_text(json.dumps({**files['state_body'], 'unrelated_note': 'new'}), encoding='utf-8')
                elif change == 'image':
                    raw = files['image'].read_bytes()
                    files['image'].write_bytes(b'X' + raw[1:])
                elif change in {'prefix', 'result'}:
                    rows = replay(files['trace']).records
                    rows[0 if change == 'prefix' else -1]['payload']['extra'] = 'changed'
                    self.write_rows(files['trace'], rows)
                result = self.verify(files, expected_result_seq=11 if change == 'sequence' else 10)
                self.assert_failed(result)

    def test_finalized_result_must_be_unique_and_terminal(self):
        for kind in ('scenario_result', 'worker_error'):
            with self.subTest(kind=kind), self.disk_fixture() as files:
                result = self.finalize(files)
                rows = replay(files['trace']).records
                self.write_rows(files['trace'], [*rows, self.event(11, 'system', kind, result['result_payload'])])
                self.assert_failed(self.verify(files), 'one_terminal_scenario_result_required')

    def test_result_without_prefix_is_a_failed_report_not_an_index_error(self):
        with self.disk_fixture() as files:
            self.write_rows(files['trace'], [self.event(1, 'system', 'scenario_result', self.validate()['result_payload'])])
            self.assert_failed(self.verify(files), 'empty_trace')


if __name__ == '__main__':
    unittest.main()
