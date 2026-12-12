import copy
import json
from pathlib import Path
import tempfile
import unittest

from elite_access.ui_events import request_arguments, verify_result, read_records, contain, recovery_status, guardian_exit_attempt, save_cleanup_report, recovery_report_verified, valid_process_report


class RequestTests(unittest.TestCase):
    def setUp(self):
        self.request = dict(owner_kind='resync-dialog', owner='0x10000', resource='0x11000',
                            holder='0x12000', movie='0x13000', questions=['Does the current Movie update?'])

    def test_bounded_current_owner_arguments(self):
        args = request_arguments(self.request)
        self.assertIn('--ui-owner', args)
        self.assertIn('2000', args)
        self.assertNotIn('--pid', args)

    def test_live_hold_refuses_before_any_process_or_file_operation(self):
        import threading
        from unittest.mock import patch, Mock
        from elite_access.ui_events import UiEventOperation
        target = Mock()
        operation = UiEventOperation('unused-project', 'unused-session', target)
        with patch('elite_access.ui_events.LIVE_GAME_ENABLED', False), \
             patch('elite_access.ui_events.spawn_with_handles') as spawn:
            with self.assertRaisesRegex(RuntimeError, 'pending_debug_exception_fix'):
                operation.run(self.request, threading.Event())
        target.assert_not_called()
        self.assertEqual(target.mock_calls, [])
        spawn.assert_not_called()

    def test_no_arbitrary_pid_code_or_profile_override(self):
        for change in ({'pid': 1}, {'code': '90'}, {'owner_kind': 'arbitrary'}, {'owner': '0x1'},
                       {'movie': '0x800000000000'}, {'holder': '0x10001'}, {'max_ms': 2001},
                       {'max_hits': True}, {'questions': []}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                request_arguments({**self.request, **change})


class ProofTests(unittest.TestCase):
    def setUp(self):
        self.config = {'mode': 'owned_game', 'source': 'native', 'session_id': 'test-session',
                       'nonce': 'a' * 64, 'target': {'pid': 5, 'creation': 100, 'path': r'C:\game.exe'},
                       'target_sha256': 'b' * 64}
        regs = {key: '0x0' for key in ('dr0', 'dr1', 'dr2', 'dr3', 'dr6', 'dr7')}
        self.rows = [self.row('ui_probe_identity', pid=5, creation_filetime='100', path=r'C:\game.exe', sha256='b' * 64, target='0x10000'),
                     self.row('ui_probe_attached'),
                     self.row('ui_probe_thread_saved', thread_id=8, creation_filetime='200', registers=regs),
                     self.row('ui_probe_hit', owner_validated=True, product_eligible=False),
                     self.row('ui_probe_thread_frozen', thread_id=8, creation_filetime='200', phase='disarm', suspend_count_before=0, private_increment=1),
                     self.row('ui_probe_thread_disarmed', thread_id=8, creation_filetime='200', registers=regs, verified=True),
                     self.row('ui_probe_thread_resumed', thread_id=8, creation_filetime='200', prior_count=1,
                         phase='disarm', expected_prior_count=1, remaining_count=0, verified=True),
                     self.row('ui_probe_thread_frozen', thread_id=8, creation_filetime='200', phase='final', suspend_count_before=0, private_increment=1),
                     self.row('ui_probe_thread_restored', thread_id=8, creation_filetime='200', registers=regs, verified=True),
                     self.row('ui_probe_thread_resumed', thread_id=8, creation_filetime='200', prior_count=1,
                         phase='final', expected_prior_count=1, remaining_count=0, verified=True),
                     self.row('ui_probe_finished', mode='owned_game', session_id='test-session', nonce='a' * 64,
                         attach_attempted=True, cleanup_verified=True, detached=True, target_exited=False,
                         cleanup_debug_events_drained=True, cleanup_queue_quiescent=True,
                         suspend_balance_verified=True, drained_debug_events=0,
                         restored_threads=1, modified_threads_exited=0, hits=1, observation_success=True, product_eligible=False)]

    def row(self, kind, **payload):
        return {'schema': 1, 'source': 'native', 'kind': kind, 'payload': {
            'mode': 'owned_game', 'session_id': 'test-session', 'nonce': 'a' * 64, **payload}}

    def test_complete_restore_and_observation_are_separate(self):
        verdict = verify_result(self.rows, self.config, 0)
        self.assertTrue(verdict['restoration_verified'])
        self.assertTrue(verdict['observation_success'])
        self.rows.insert(-1, self.row('ui_probe_error', reason='owner_changed'))
        self.rows[-1]['payload']['observation_success'] = False
        verdict = verify_result(self.rows, self.config, 2)
        self.assertTrue(verdict['restoration_verified'])
        self.assertFalse(verdict['observation_success'])

    def test_never_attached_cancellation_does_not_require_detach(self):
        row = self.row('ui_probe_finished', mode='owned_game', session_id='test-session', nonce='a' * 64,
                       attach_attempted=False, attached_once=False, no_attach_verified=True, dr_modified_once=False,
                       dr_modification_attempted=False,
                       cleanup_verified=True, detached=False, product_eligible=False)
        verdict = verify_result([row], self.config, 0)
        self.assertTrue(verdict['no_attach_verified'])
        self.assertFalse(verdict['restoration_verified'])
        self.assertFalse(verdict['observation_success'])
        self.assertFalse(verify_result([self.rows[2], row], self.config, 0)['no_attach_verified'])
        self.assertFalse(verify_result([self.row('ui_probe_armed'), row], self.config, 0)['no_attach_verified'])
        self.assertFalse(verify_result([self.row('ui_probe_thread_frozen', thread_id=8, creation_filetime='200',
            phase='disarm', suspend_count_before=0, private_increment=1), row], self.config, 0)['no_attach_verified'])
        row['payload']['attached_once'] = True
        self.assertFalse(verify_result([row], self.config, 0)['no_attach_verified'])
        row['payload']['attached_once'] = False
        row['payload']['cleanup_verified'] = False
        self.assertFalse(verify_result([row], self.config, 0)['no_attach_verified'])

    def test_corrupt_identity_registers_and_scope_never_prove_restore(self):
        variants = []
        for kind, change in (('ui_probe_identity', {'creation_filetime': '101'}), ('ui_probe_identity', {'sha256': 'c'*64}),
                            ('ui_probe_identity', {'creation_filetime': '²'}),
                            ('ui_probe_thread_restored', {'creation_filetime': '201'}), ('ui_probe_thread_restored', {'verified': False}),
                            ('ui_probe_finished', {'nonce': 'c'*64}), ('ui_probe_finished', {'cleanup_verified': False}),
                            ('ui_probe_finished', {'target_exited': True}), ('ui_probe_finished', {'product_eligible': True}),
                            ('ui_probe_finished', {'restored_threads': 0}), ('ui_probe_thread_saved', {'nonce': 'c'*64})):
            rows = copy.deepcopy(self.rows)
            next(row for row in rows if row['kind'] == kind)['payload'].update(change)
            variants.append(rows)
        variants += [self.rows + [self.rows[-1]], [*self.rows[:2], self.rows[4], self.rows[2], self.rows[-1]]]
        for rows in variants:
            with self.subTest(rows=rows):
                self.assertFalse(verify_result(rows, self.config, 0)['restoration_verified'])

    def test_restored_registers_without_drained_queue_do_not_prove_cleanup(self):
        for field in ('cleanup_debug_events_drained', 'cleanup_queue_quiescent', 'suspend_balance_verified'):
            for value in (None, False, 1):
                rows = copy.deepcopy(self.rows)
                rows[-1]['payload'][field] = value
                with self.subTest(field=field, value=value):
                    self.assertFalse(verify_result(rows, self.config, 0)['restoration_verified'])
        rows = copy.deepcopy(self.rows)
        rows[-1]['payload']['drained_debug_events'] = 1
        self.assertFalse(verify_result(rows, self.config, 0)['restoration_verified'])

    def test_every_private_suspend_increment_requires_matching_resume(self):
        variants = []
        for change in ({'prior_count': 2}, {'remaining_count': 1}, {'verified': False}, {'creation_filetime': '201'}, {'phase': 'disarm'}):
            rows = copy.deepcopy(self.rows)
            next(row for row in rows if row['kind'] == 'ui_probe_thread_resumed' and row['payload']['phase'] == 'final')['payload'].update(change)
            variants.append(rows)
        variants.append([row for row in self.rows if row['kind'] != 'ui_probe_thread_resumed'])
        for rows in variants:
            self.assertFalse(verify_result(rows, self.config, 0)['restoration_verified'])
        rows = copy.deepcopy(self.rows)
        next(row for row in rows if row['kind'] == 'ui_probe_thread_frozen' and row['payload']['phase'] == 'final')['payload']['suspend_count_before'] = 2
        next(row for row in rows if row['kind'] == 'ui_probe_thread_resumed' and row['payload']['phase'] == 'final')['payload'].update(prior_count=3, expected_prior_count=3, remaining_count=2)
        self.assertTrue(verify_result(rows, self.config, 0)['restoration_verified'])

    def test_aggregate_exited_count_cannot_replace_exact_thread_exit_evidence(self):
        rows = copy.deepcopy(self.rows)
        rows = [row for row in rows if row['kind'] not in ('ui_probe_thread_restored', 'ui_probe_thread_resumed',
            'ui_probe_thread_frozen', 'ui_probe_thread_disarmed')]
        rows[-1]['payload'].update(restored_threads=0, modified_threads_exited=1)
        self.assertFalse(verify_result(rows, self.config, 0)['restoration_verified'])
        rows.insert(-1, self.row('ui_probe_thread_exited', thread_id=8, creation_filetime='200',
                                was_modified=True, method='debug_event', exit_code=0))
        self.assertTrue(verify_result(rows, self.config, 0)['restoration_verified'])
        rows[-2]['payload']['creation_filetime'] = '201'
        self.assertFalse(verify_result(rows, self.config, 0)['restoration_verified'])

    def test_drained_event_requires_actual_continue_and_owned_site(self):
        rows = copy.deepcopy(self.rows)
        event = self.row('ui_probe_cleanup_event', drain_index=1, continue_verified=True,
            continue_status='DBG_CONTINUE', consumed_own_exception=True, event_code=1,
            classification='saved_armed_dr0_b0_exact_site_no_tf', first_chance=True,
            exception_code='0x80000004', site='0x10000')
        rows.insert(-1, event)
        rows[-1]['payload']['drained_debug_events'] = 1
        self.assertTrue(verify_result(rows, self.config, 0)['restoration_verified'])
        for change in ({'continue_verified': False}, {'continue_status': 'DBG_EXCEPTION_NOT_HANDLED'},
                       {'consumed_own_exception': False}, {'site': '0x10001'}, {'drain_index': 2}):
            invalid = copy.deepcopy(rows)
            invalid[-2]['payload'].update(change)
            self.assertFalse(verify_result(invalid, self.config, 0)['restoration_verified'])

    def test_lifecycle_evidence_must_belong_to_restored_thread_and_be_ordered(self):
        rows = copy.deepcopy(self.rows)
        for row in rows:
            if row['kind'] in ('ui_probe_thread_frozen', 'ui_probe_thread_resumed'):
                row['payload']['thread_id'] = 9
        self.assertFalse(verify_result(rows, self.config, 0)['restoration_verified'])
        rows = copy.deepcopy(self.rows)
        exited = self.row('ui_probe_thread_exited', thread_id=8, creation_filetime='200',
                         was_modified=True, method='debug_event', exit_code=0)
        rows.insert(4, exited)
        self.assertFalse(verify_result(rows, self.config, 0)['restoration_verified'])

    def test_missing_final_line_is_not_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'native.jsonl'
            path.write_text(json.dumps(self.rows[0]), encoding='utf-8')
            with self.assertRaises(ValueError):
                read_records(path)


class ContainmentTests(unittest.TestCase):
    def test_saved_containment_requires_same_target_and_helper_exit_proof(self):
        target = {'pid': 1, 'creation': 2, 'path': 'target'}
        helper = {'pid': 3, 'creation': 4, 'path': 'helper'}
        metadata = {'target': target, 'helper': helper, 'nonce': 'a'*64, 'session_id': 'fixture'}
        def exited(identity):
            return {'identity': identity, 'status': 'exited', 'running': False, 'signaled': True,
                    'exit_code': 1, 'method': 'owned_handle_wait', 'handle_verified': True}
        report = {'nonce': 'a'*64, 'session_id': 'fixture', 'product_eligible': False,
                  'outcome': 'contained_by_target_termination', 'restoration_verified': False,
                  'reporter': 'guardian', 'supervision_finished': True,
                  'helper_state': exited(helper), 'target_state': exited(target)}
        self.assertTrue(recovery_report_verified(report, metadata))
        for key, change in (('helper_state', {'identity': target}), ('helper_state', {'signaled': False}),
                            ('target_state', {'status': 'unknown'}), ('target_state', {'exit_code': None})):
            invalid = copy.deepcopy(report)
            invalid[key].update(change)
            self.assertFalse(recovery_report_verified(invalid, metadata))

    def test_recording_failure_does_not_abort_recovery(self):
        from unittest.mock import patch
        report = {'outcome': 'uncontained_failure', 'recovery_handles_retained': True}
        with patch('elite_access.ui_events.save_json', side_effect=PermissionError('fixture read collision')):
            self.assertFalse(save_cleanup_report('unused', report))
        self.assertTrue(report['recovery_handles_retained'])
        self.assertEqual(report['outcome'], 'uncontained_failure')
        self.assertIn('report_write_error', report)

    def test_guardian_unknown_exit_is_not_completion(self):
        from unittest.mock import Mock
        guardian = Mock()
        guardian.probe.return_value = {'status': 'running'}
        guardian.request_termination_native.return_value = {'request_accepted': False, 'error': 'access_denied'}
        guardian.wait_exit.return_value = {'status': 'unknown', 'signaled': None, 'error': 'wait_failed'}
        result = guardian_exit_attempt(guardian)
        self.assertFalse(result['verified'])
        self.assertEqual(result['request']['error'], 'access_denied')
        guardian.close.assert_not_called()

    def capabilities(self, target_accepted=True, target_pending=False):
        events = []

        class Cap:
            def __init__(self, name):
                self.name = name

            def status(self):
                return 'running'

            def request_termination_native(self):
                events.append(self.name + '_request')
                return {'request_accepted': target_accepted if self.name == 'target' else True, 'signaled': False,
                        'termination_pending_verified': target_pending if self.name == 'target' else False}

            def wait_exit(self, timeout):
                events.append(self.name + '_wait')
                return {'signaled': True, 'status': 'exited', 'exit_code': 1}

        return Cap('target'), Cap('helper'), events

    def test_request_target_then_clean_debugger_then_wait_target(self):
        target, helper, events = self.capabilities()
        report = contain(target, helper, 'hung')
        self.assertEqual(events, ['target_request', 'helper_request', 'helper_wait', 'target_wait'])
        self.assertEqual(report['outcome'], 'contained_by_target_termination')
        self.assertFalse(report['restoration_verified'])

    def test_rejected_target_termination_never_kills_helper(self):
        target, helper, events = self.capabilities(False)
        self.assertEqual(contain(target, helper, 'hung')['outcome'], 'uncontained_failure')
        self.assertEqual(events, ['target_request'])

    def test_verified_already_terminating_target_allows_debugger_cleanup(self):
        target, helper, events = self.capabilities(False, True)
        result = contain(target, helper, 'peer_ended_after_request')
        self.assertEqual(events, ['target_request', 'helper_request', 'helper_wait', 'target_wait'])
        self.assertEqual(result['outcome'], 'contained_by_target_termination')
        self.assertFalse(result['target_termination_request']['request_accepted'])
        self.assertTrue(result['target_termination_request']['termination_pending_verified'])

    def test_recovery_rejects_an_outside_job(self):
        target, helper, events = self.capabilities()
        with tempfile.TemporaryDirectory() as directory:
            session = Path(directory) / 'session'
            state = {'session_id': 'session', 'game': {'pid': 1, 'creation': 2, 'path': 'x'},
                     'ui_event_job': {'job': str(Path(directory) / ('a' * 32)), 'session_id': 'session'}}
            self.assertFalse(recovery_status(state, session, timeout=0)['complete'])


class RecoveryShapeTests(unittest.TestCase):
    def setUp(self):
        self.target = {'pid': 1, 'creation': 2, 'path': 'target'}
        self.helper = {'pid': 3, 'creation': 4, 'path': 'helper'}
        self.metadata = {'target': self.target, 'helper': self.helper,
                         'nonce': 'a' * 64, 'session_id': 'fixture'}
        self.report = {'nonce': 'a' * 64, 'session_id': 'fixture', 'product_eligible': False,
                       'outcome': 'contained_by_target_termination', 'restoration_verified': False,
                       'reporter': 'guardian', 'supervision_finished': True,
                       'helper_state': self.exited(self.helper), 'target_state': self.exited(self.target)}

    @staticmethod
    def exited(identity):
        return {'identity': identity, 'status': 'exited', 'running': False, 'signaled': True,
                'exit_code': 1, 'method': 'owned_handle_wait', 'handle_verified': True}

    def test_non_object_json_reports_and_metadata_are_rejected(self):
        self.assertTrue(recovery_report_verified(self.report, self.metadata))
        for value in (None, [], [1], False, 0, 1.5, '', 'report'):
            with self.subTest(value=value):
                self.assertFalse(recovery_report_verified(value, self.metadata))
                self.assertFalse(recovery_report_verified(self.report, value))
                self.assertFalse(valid_process_report(value, self.helper, 'exited'))
                self.assertFalse(valid_process_report(self.exited(self.helper), value, 'exited'))

    def test_missing_or_malformed_identity_never_matches_itself(self):
        invalid = [None, [], ['identity'], True, 1, 'identity', {}, {'path': 'x'}]
        invalid += [{**self.helper, field: value} for field, values in (
            ('pid', (True, 3.0, '3', 0, 0x100000000)),
            ('creation', (False, 4.0, '4', 0, 1 << 64)),
            ('path', (None, [], '', 'bad\0path')),
        ) for value in values]
        for identity in invalid:
            with self.subTest(identity=identity):
                self.assertFalse(valid_process_report(self.exited(identity), identity, 'exited'))
                report, metadata = copy.deepcopy(self.report), copy.deepcopy(self.metadata)
                report['helper_state']['identity'] = identity
                metadata['helper'] = identity
                self.assertFalse(recovery_report_verified(report, metadata))

    def test_absent_job_is_unused_but_malformed_job_is_unverified(self):
        with tempfile.TemporaryDirectory() as directory:
            session = Path(directory) / 'fixture'
            self.assertEqual(recovery_status({}, session, timeout=0)['outcome'], 'not_used')
            state = {'session_id': 'fixture', 'game': self.target}
            for value in (None, [], [1], False, 0, '', 'job', {}):
                with self.subTest(job=value):
                    result = recovery_status({**state, 'ui_event_job': value}, session, timeout=0)
                    self.assertEqual(result, {'complete': False, 'outcome': 'ui_event_job_unverified'})
            for value in (None, [], False, 'state'):
                self.assertFalse(recovery_status(value, session, timeout=0)['complete'])
            metadata = {**self.metadata, 'job': str(session / 'ui-events' / ('a' * 32))}
            for field in ('target', 'job'):
                for value in (None, [], False, 1):
                    with self.subTest(field=field, value=value):
                        self.assertFalse(recovery_status({**state, 'ui_event_job': {**metadata, field: value}},
                                                         session, timeout=0)['complete'])
            self.assertFalse(recovery_status({**state, 'game': ['invalid'], 'ui_event_job': metadata},
                                             session, timeout=0)['complete'])

    def test_non_object_files_do_not_hide_a_valid_guardian_result(self):
        with tempfile.TemporaryDirectory() as directory:
            session = Path(directory) / 'fixture'
            job = session / 'ui-events' / ('a' * 32)
            job.mkdir(parents=True)
            state = {'session_id': 'fixture', 'game': self.target,
                     'ui_event_job': {**self.metadata, 'job': str(job)}}
            for value in (None, [], [1], False, 0, 'result'):
                with self.subTest(value=value):
                    for name in ('result.json', 'guardian-result.json'):
                        (job / name).write_text(json.dumps(value), encoding='utf-8')
                    self.assertEqual(recovery_status(state, session, timeout=0)['outcome'],
                                     'ui_event_recovery_pending')
                    (job / 'guardian-result.json').write_text(json.dumps(self.report), encoding='utf-8')
                    result = recovery_status(state, session, timeout=0)
                    self.assertTrue(result['complete'])
                    self.assertEqual(Path(result['report']).name, 'guardian-result.json')


if __name__ == '__main__':
    unittest.main()
