from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from elite_access.menu_archive_replay import audit_menu_archive
from elite_access.observation_context import CurrentContent, _digest
from elite_access.protocol import SpeechLease, SpeechMessage


class MenuArchiveReplayTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.build = 'a' * 64
        self.session = 'closed-test'
        self.session_dir = self.root / 'sessions' / self.session
        self.trace = self.session_dir / self.session / 'observations.jsonl'
        self.trace.parent.mkdir(parents=True)
        self.generation = self.root / 'current-menu' / self.session / '1'
        self.worker = 'd' * 32
        self.reader = self.generation / self.worker
        self.reader.mkdir(parents=True)
        self.game = {'pid': 10, 'creation': 100, 'path': r'C:\games\game.exe'}
        self.state = {'mode': 'product', 'phase': 'closed', 'game_still_running': False,
                      'product_running': False,
                      'game': self.game, 'game_exit': {'identity': self.game, 'status': 'exited',
                          'running': False, 'method': 'owned_handle_wait', 'handle_verified': True,
                          'signaled': True, 'exit_code': 0},
                      'cleanup_state': 'complete', 'speech_output': {'complete': True, 'lost_result_records': 0},
                      'build_id': self.build, 'session_id': self.session, 'generation': 1}
        self.moment = datetime(2026, 11, 14, tzinfo=timezone.utc)
        self.start = 100_000_000_000
        self.cert, self.stage, verified = self.publication(1, self.start)
        self.fence_end = self.packet_end(5)
        self.baseline = self.packet_end(1)
        self.ends = [self.baseline, self.fence_end]
        self.starts = []
        self.cold = {'kind': 'addressless_registered_ui_research', 'complete': True,
                     'session_id': self.session, 'build_id': self.build, 'generation': None,
                     'game': self.game, 'packet_end': self.baseline,
                     'candidates': [{'details': {'menu_state': 'supported_home'}}],
                     'stage_timing': {k: self.stage[k] for k in (
                         'clock', 'reader_artifact_id', 'capture_sequence', 'cold_native_end_return_ns',
                         'cold_compile_return_ns')}}
        self.fence = {'kind': 'same_reader_current_dependency_fence', 'complete': True,
                      'baseline_packet_id': 1, 'packet_end': self.fence_end,
                      'stage_timing': self.artifact_stage(self.stage)}
        self.key = f'current_menu:{"e" * 32}:11:20'
        self.token = 'f' * 32
        self.lease = SpeechLease(self.build, self.session, 1, 'current_menu', 20,
                                 self.wall(300), self.wall(10_200))
        self.prep = asdict(SpeechMessage('Continue', 50, self.key, lease=self.lease))
        events = {'key': self.key, 'token': self.token, 'user_heard': None}
        self.submit = {**events, 'priority': 50, 'event_observed_at': self.wall(400),
                       'event_observed_monotonic_ns': self.start + 400_000_000}
        self.started = {**events, 'start_callback_entered_at': self.wall(500),
                        'start_callback_entered_monotonic_ns': self.start + 500_000_000,
                        'event_observed_monotonic_ns': self.start + 500_000_000}
        self.finished = {**events, 'event_observed_monotonic_ns': self.start + 600_000_000,
                         'cleanup_verified': True, 'result': {'status_code': 0, 'outcome': 'completed',
                         'user_heard': None, 'submitted': True, 'start_mark_received': True, 'sync_returned': True,
                         'callback_error': None, 'callback_released': True, 'end_mark_received': False}}
        self.rows = [('speech_prepared', self.prep), ('speech_submitting', self.submit),
                     ('current_menu_verified', verified), ('speech_started', self.started),
                     ('speech_finished', self.finished)]

    def wall(self, milliseconds):
        return (self.moment + timedelta(milliseconds=milliseconds)).isoformat()

    @staticmethod
    def artifact_stage(stage):
        return {k: v for k, v in stage.items() if k not in ('validation_return_ns', 'pending_publication_ns')}

    def publication(self, observation_seq, start):
        content = CurrentContent('screen', 'button', role='button', label='Continue', focused=True)
        stages = dict(zip(('cold_native_end_return_ns', 'cold_compile_return_ns', 'prepare_return_ns',
                           'verify_entry_ns', 'readback_completed_ns', 'validation_return_ns', 'pending_publication_ns'),
                          (start + delta * 1_000_000 for delta in (0, 10, 20, 30, 200, 295, 305))))
        stages.update(clock='worker_monotonic_ns', capture_sequence=1, reader_artifact_id=self.worker,
                      observation_seq=observation_seq, fence_sequence=observation_seq)
        certificate = {'context': {'build_id': self.build, 'session_id': self.session, 'run_id': 'e' * 32},
                       'source': {'producer_id': 'fixed_current_menu_reader', 'binding_id': 'same_reader_current_dependencies',
                                  'producer_sha256': 'f' * 64, 'recipe_sha256': '1' * 64},
                       'context_epoch': 11, 'speech_revision': 20, 'observation_seq': observation_seq,
                       'context_fingerprint': 'b' * 64, 'binding_fingerprint': 'c' * 64, 'content_digest': _digest(content),
                       'started_ns': stages['verify_entry_ns'], 'completed_ns': stages['readback_completed_ns'],
                       'expires_ns': stages['readback_completed_ns'] + 10_000_000_000, 'fence_span_ns': 170_000_000,
                       'clock': 'issuer_local_monotonic_ns'}
        return certificate, stages, {'observation': {'content': content.to_record(), 'certificate': certificate},
                                     'context_texts': [],
                                     'stage_timing': stages}

    def packet_end(self, packet):
        return {'packet_id': packet, 'command_id': packet + 3, 'commands': 2,
                'first_command_id': packet + 1, 'last_command_id': packet + 2, 'pid': self.game['pid'],
                'creation_filetime': str(self.game['creation']), 'build_id': self.build,
                'validated': True, 'pending': False, 'identity_and_file_verified_at_end': True,
                'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3',
                'anchor_validation': 'per_request_and_end', 'atomic_snapshot': False, 'aba_excluded': False}

    def save(self, *, trace_tail='', closed_count=None):
        state = {**self.state, 'events': len(self.rows) if closed_count is None else closed_count}
        (self.session_dir / 'state.json').write_text(json.dumps(state), encoding='utf-8')
        with self.trace.open('w', encoding='utf-8') as stream:
            for seq, (kind, payload) in enumerate(self.rows, 1):
                record = {'schema': 1, 'build_id': self.build, 'session_id': self.session, 'source': 'system',
                          'seq': seq, 'observed_at': self.wall(350), 'kind': kind, 'payload': payload}
                stream.write(json.dumps(record) + '\n')
            stream.write(trace_tail)
        for name, record in (('capture-000001-raw.json', self.cold), ('fence-000001-result.json', self.fence)):
            (self.reader / name).write_text(json.dumps(record), encoding='utf-8')
        rows = [{'schema': 1, 'source': 'native', 'kind': kind, 'payload': packet}
                for kind, packets in (('native_packet_started', self.starts), ('native_packet_finished', self.ends))
                for packet in packets]
        (self.reader / 'reads.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')

    def audit(self):
        return audit_menu_archive(self.session_dir, self.generation)

    def home_cold_route(self):
        self.stage['verification_route'] = 'home_cold_final_recheck'
        self.stage['verify_entry_ns'] = self.start - 10_000_000
        self.cert['started_ns'] = self.stage['verify_entry_ns']
        self.cert['fence_span_ns'] = self.cert['completed_ns'] - self.cert['started_ns']
        self.cold['stage_timing']['home_final_recheck_started_ns'] = self.cert['started_ns']
        self.cold['candidates'] = [{'root_class': 'MainMenuApp', 'target_mask_and_gate_pass': True,
            'details': {'menu_state': 'supported_home', 'named_and_content_focus_agree': True,
                        'named_focus': {'state': 'current_named_reference_with_display_root_membership',
                                        'all_dependencies_rechecked': True}}}]
        self.fence = {'kind': 'current_home_cold_final_recheck', 'complete': True,
                      'baseline_packet_id': 1, 'packet_end': self.baseline,
                      'stage_timing': self.artifact_stage(self.stage)}
        self.ends = [self.baseline]

    def test_home_cold_final_recheck_uses_one_strict_native_packet(self):
        self.home_cold_route()
        self.save()
        attempt, = self.audit()['attempts']
        self.assertEqual(attempt['status'], 'completed')
        self.assertEqual(attempt['native']['baseline_native_end_command'], 4)
        self.assertEqual(attempt['native']['native_end_command'], 4)
        self.ends.append(self.baseline)
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'duplicate_native_packet_end')

    def test_home_cold_route_rejects_mismatched_scope_start_and_packet(self):
        for field in ('scope', 'start', 'packet', 'kind', 'cutoff'):
            with self.subTest(field=field):
                self.setUp()
                self.home_cold_route()
                if field == 'scope':
                    self.cold['candidates'][0]['details']['named_focus']['all_dependencies_rechecked'] = False
                elif field == 'start':
                    self.cold['stage_timing']['home_final_recheck_started_ns'] += 1
                elif field == 'packet':
                    self.fence['packet_end'] = self.fence_end
                elif field == 'kind':
                    self.fence['kind'] = 'same_reader_current_dependency_fence'
                else:
                    self.rows.insert(0, ('current_menu_input_epoch', {'epoch': 1,
                        'cutoff_ns': self.cert['started_ns'] + 1}))
                self.save()
                self.assertNotIn('completed', self.audit()['counts'])

    def test_warm_route_allows_valid_extra_cold_mark(self):
        self.cold['stage_timing']['home_final_recheck_started_ns'] = self.start - 1
        self.save()
        self.assertEqual(self.audit()['counts'], {'completed': 1})
        self.cold['stage_timing']['home_final_recheck_started_ns'] = self.start + 1
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'invalid_home_cold_start')

    def menu_cold_route(self):
        self.home_cold_route()
        self.stage['verification_route'] = 'menu_cold_final_recheck'
        raw_stage = self.cold['stage_timing']
        raw_stage['menu_final_recheck_started_ns'] = raw_stage.pop('home_final_recheck_started_ns')
        self.cold['candidates'][0]['details']['menu_state'] = 'supported_help'
        self.rows[2][1]['context_texts'] = [['description', 'Verified menu description']]
        self.fence.update(kind='current_menu_cold_final_recheck', stage_timing=self.artifact_stage(self.stage))
        key = f'{self.key}:{"1" * 32}'
        for event in (self.prep, self.submit, self.started, self.finished):
            event['key'] = key

    def test_menu_cold_final_recheck_binds_non_home_scope_and_one_native_end(self):
        self.menu_cold_route()
        self.save()
        attempt, = self.audit()['attempts']
        self.assertEqual(attempt['status'], 'completed')
        self.assertEqual(attempt['native']['native_end_command'], attempt['native']['baseline_native_end_command'])
        self.assertEqual(attempt['message_content_correspondence']['format'], 'help_heading_then_description')

        candidate = self.cold['candidates'][0]
        candidate['root_class'] = 'OptionScreen2App'
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'menu_cold_scope_mismatch')
        candidate['root_class'] = 'MainMenuApp'
        candidate['details']['menu_state'] = 'supported_home'
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'menu_cold_scope_mismatch')

    def test_menu_cold_final_recheck_rejects_mismatched_start_and_end(self):
        self.menu_cold_route()
        self.cold['stage_timing']['menu_final_recheck_started_ns'] += 1
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'menu_cold_start_mismatch')
        self.cold['stage_timing']['menu_final_recheck_started_ns'] -= 1
        self.fence['packet_end'] = self.fence_end
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'menu_cold_fence_mismatch')

    def test_cert_that_raced_after_submit_does_not_replace_issuing_cert(self):
        _, _, later = self.publication(2, self.start + 140_000_000)
        self.rows.insert(3, ('current_menu_verified', later))
        self.save()
        report = self.audit()
        self.assertEqual(report['counts'], {'completed': 1})
        attempt, = report['attempts']
        self.assertEqual((attempt['certificate_seq'], attempt['certificate_observation_seq']), (3, 1))
        self.assertEqual(attempt['native']['native_end_command'], 8)
        self.assertIsNone(attempt['user_heard'])

    def test_duplicate_compatible_publication_is_ambiguous(self):
        _, _, duplicate = self.publication(2, self.start)
        self.rows.insert(3, ('current_menu_verified', duplicate))
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'ambiguous_issuing_publication')

    def test_original_native_end_is_required_and_must_match(self):
        for ends, code in (([self.baseline], 'native_packet_end_missing'),
                           ([self.baseline, self.fence_end, self.fence_end], 'duplicate_native_packet_end'),
                           ([self.baseline, {**self.fence_end, 'creation_filetime': '101'}], 'native_packet_end_mismatch')):
            with self.subTest(code=code):
                self.ends = ends
                self.save()
                self.assertEqual(self.audit()['attempts'][0]['code'], code)

    def home_roster_route(self):
        self.cold['candidates'] = [{'root_class': 'MainMenuApp', 'target_mask_and_gate_pass': True,
                                    'details': {'menu_state': 'supported_home'}}]
        self.fence = {'kind': 'verified_current_home_roster', 'complete': True,
                      'baseline_packet_id': 1, 'packet_end': self.fence_end, 'request_count': 2,
                      'packet_start': {'packet_id': 5, 'command_id': 5, 'pid': 10,
                                       'creation_filetime': '100', 'build_id': self.build,
                                       'pending': True, 'validated': False,
                                       'mapping_validation': 'packet_observed_pages_ranges_end_pending_v3'},
                      'stage_timing': self.artifact_stage(self.stage),
                      **{k: self.cert[k] for k in ('content_digest', 'binding_fingerprint',
                                                  'context_fingerprint', 'observation_seq')}}

    def test_home_roster_requires_bound_certificate_and_both_real_packets(self):
        self.home_roster_route()
        self.save()
        self.assertEqual(self.audit()['counts'], {'completed': 1})
        for field in ('content_digest', 'binding_fingerprint', 'context_fingerprint', 'observation_seq'):
            with self.subTest(field=field):
                original = self.fence[field]
                self.fence[field] = 'wrong'
                self.save()
                self.assertEqual(self.audit()['attempts'][0]['code'], 'home_roster_certificate_mismatch')
                self.fence[field] = original
        for field, value in (('packet_id', 1), ('pid', 11), ('creation_filetime', '101'),
                             ('command_id', 6), ('validated', True)):
            with self.subTest(start=field):
                original = self.fence['packet_start'][field]
                self.fence['packet_start'][field] = value
                self.save()
                self.assertEqual(self.audit()['attempts'][0]['code'], 'home_roster_packet_mismatch')
                self.fence['packet_start'][field] = original
        self.fence['request_count'] = 3
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'home_roster_packet_mismatch')
        self.fence['request_count'] = 2
        self.ends = [self.baseline]
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'native_packet_end_missing')
        self.ends = [self.fence_end]
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'native_packet_end_missing')
        self.ends = [self.baseline, self.fence_end]
        self.cold['candidates'][0]['target_mask_and_gate_pass'] = False
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'home_roster_scope_mismatch')

    def hmenu_roster_route(self):
        self.home_roster_route()
        details = self.cold['candidates'][0]['details']
        details.update(menu_state='supported_help', named_and_content_focus_agree=True,
                       menu={'view_class': 'components.panels::HMenuPanel', 'status': 'supported_help',
                             'current_renderer_count': 5})
        published = self.rows[2][1]
        published['context_texts'] = [['description', 'Exact menu description.']]
        content = published['observation']['content']
        content.update(position=2, count=5, position_scope='current_visibleItemRenderers_vector')
        self.cert['content_digest'] = _digest(CurrentContent(**content))
        self.fence.update(kind='verified_current_hmenu_roster', row_count=5,
                          content_digest=self.cert['content_digest'])
        self.starts = [dict(self.fence['packet_start'])]
        key = f'{self.key}:{"1" * 32}'
        for event in (self.prep, self.submit, self.started, self.finished):
            event['key'] = key
        self.prep['text'] = 'Continue, 현재 표시 5개 중 2'

    def test_hmenu_roster_binds_new_read_to_original_screen_and_both_native_packets(self):
        self.hmenu_roster_route()
        self.save()
        attempt, = self.audit()['attempts']
        self.assertEqual(attempt['status'], 'completed')
        self.assertEqual(attempt['native']['native_packet_id'], self.fence_end['packet_id'])
        self.assertEqual(attempt['message_content_correspondence']['format'], 'help_heading_then_description')

        for record, field, changed, code in (
                (self.fence, 'row_count', 4, 'hmenu_roster_count_mismatch'),
                (self.fence, 'content_digest', '0' * 64, 'hmenu_roster_certificate_mismatch'),
                (self.fence, 'request_count', 3, 'hmenu_roster_packet_mismatch'),
                (self.starts[0], 'pid', 999, 'hmenu_roster_native_packet_start_mismatch'),
                (self.cold['candidates'][0]['details']['menu'], 'view_class', 'OtherPanel',
                 'hmenu_roster_scope_mismatch')):
            with self.subTest(field=field):
                original = record[field]
                record[field] = changed
                self.save()
                self.assertEqual(self.audit()['attempts'][0]['code'], code)
                record[field] = original

        self.ends = [self.baseline]
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'native_packet_end_missing')
        self.starts = []
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'hmenu_roster_native_packet_start_missing')

    def test_hmenu_footer_audit_requires_its_retained_panel_and_footer_content(self):
        self.hmenu_roster_route()
        published = self.rows[2][1]
        published['context_texts'] = []
        content = published['observation']['content']
        content.update(label='Back to main menu', position=None, count=None, position_scope=None)
        digest = _digest(CurrentContent(**content))
        self.cert['content_digest'] = digest
        self.fence.update(content_digest=digest, scope='supported_horizontal_back', focus_branch='footer')
        for event in (self.prep, self.submit, self.started, self.finished):
            event['key'] = self.key
        self.prep['text'] = 'Back to main menu'
        self.save()
        self.assertEqual(self.audit()['counts'], {'completed': 1})
        self.fence['scope'] = 'supported_options'
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'hmenu_roster_scope_mismatch')

    def test_hmenu_options_audit_requires_matching_scope_class_and_enabled_value(self):
        self.hmenu_roster_route()
        scope = 'supported_options'
        details = self.cold['candidates'][0]['details']
        details.update(menu_state=scope, menu={'view_class': 'components.panels::HMenuPanelThin',
                                               'status': scope, 'current_renderer_count': 5})
        content = self.rows[2][1]['observation']['content']
        content['local_enabled'] = True
        digest = _digest(CurrentContent(**content))
        self.cert['content_digest'] = digest
        self.fence.update(content_digest=digest, scope=scope, focus_branch='card')
        for event in (self.prep, self.submit, self.started, self.finished):
            event['key'] = self.key
        self.prep['text'] = 'Continue, 현재 표시 5개 중 2, 설명: Exact menu description.'
        self.save()
        self.assertEqual(self.audit()['counts'], {'completed': 1})
        self.fence['focus_branch'] = 'footer'
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'hmenu_roster_scope_mismatch')

    def test_projection_must_correspond_to_same_certificate_and_packet(self):
        pair = {k: self.cert[k] for k in ('context_epoch', 'observation_seq', 'context_fingerprint',
                                        'binding_fingerprint', 'content_digest', 'completed_ns')}
        pair.update(kind='current_menu_projection_pair_diagnostic', authority=False, native_packet_id=5,
                    stage_timing=self.artifact_stage(self.stage))
        self.fence = {'kind': 'private_prepared_selection_research', 'complete': True, 'native_packet_id': 5}
        self.save()
        path = self.reader / 'fence-000001-pair.json'
        path.write_text(json.dumps(pair), encoding='utf-8')
        self.assertEqual(self.audit()['counts'], {'completed': 1})
        pair['binding_fingerprint'] = '2' * 64
        path.write_text(json.dumps(pair), encoding='utf-8')
        self.assertEqual(self.audit()['attempts'][0]['code'], 'projection_pair_mismatch')

    def test_missing_start_and_incomplete_finish_do_not_pass(self):
        self.rows = [row for row in self.rows if row[0] != 'speech_started']
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'speech_start_missing')
        self.rows.insert(-1, ('speech_started', self.started))
        self.finished['result']['callback_released'] = False
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'unverified_speech_completion')

    def test_cancelled_and_failed_attempts_do_not_pass(self):
        for outcome, status, code in (('cancelled', 'cancelled', 1223), ('unverified', 'failed', 1)):
            with self.subTest(outcome=outcome):
                self.finished['result'].update(outcome=outcome, status_code=code)
                self.save()
                report = self.audit()
                self.assertEqual(report['counts'], {status: 1})
                self.assertNotIn('native', report['attempts'][0])

    def test_duplicate_start_and_token_mismatch_do_not_pass(self):
        self.rows.insert(-1, ('speech_started', self.started))
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'duplicate_speech_event')
        self.rows.pop(-2)
        self.started['token'] = '1' * 32
        self.save()
        self.assertNotIn('completed', self.audit()['counts'])

    def test_expired_certificate_is_rejected_for_start(self):
        time = self.cert['expires_ns']
        self.started.update(start_callback_entered_monotonic_ns=time, event_observed_monotonic_ns=time)
        self.finished['event_observed_monotonic_ns'] = time + 1
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'certificate_not_current_at_submission_or_start')

    def test_truncated_trace_and_unclean_archive_fail_closed(self):
        self.save(trace_tail='{"schema":')
        report = self.audit()
        self.assertEqual((report['status'], report['counts']), ('partial', {}))
        self.save(closed_count=len(self.rows) + 1)
        report = self.audit()
        self.assertEqual((report['status'], report['diagnostics'][0]['code']),
                         ('partial', 'trace_shorter_than_closed_count'))
        self.state['speech_output']['lost_result_records'] = 1
        self.save()
        report = self.audit()
        self.assertEqual(report['diagnostics'][0]['code'], 'recorded_speech_cleanup_incomplete')

    def test_unavailable_issuance_is_not_inferred_from_callback(self):
        self.rows = [row for row in self.rows if row[0] != 'current_menu_verified']
        self.save()
        report = self.audit()
        self.assertEqual(report['counts'], {'unsupported': 1})
        self.assertEqual(report['attempts'][0]['code'], 'issuing_publication_unavailable')

    def test_earlier_generation_is_outside_supplied_archive(self):
        self.state['generation'] = 2
        self.save()
        report = self.audit()
        self.assertEqual(report['counts'], {'unsupported': 1})
        self.assertEqual(report['attempts'][0]['code'], 'earlier_speech_generation')

    def test_prepared_message_must_match_archived_content(self):
        self.prep['text'] = 'Exit'
        self.save()
        attempt, = self.audit()['attempts']
        self.assertEqual((attempt['status'], attempt['code']), ('invalid', 'prepared_text_mismatch'))
        self.assertTrue(attempt['transport_completion_verified'])
        self.assertEqual(attempt['message_content_correspondence'], 'mismatch')

    def test_unrecorded_formatter_fields_limit_correspondence(self):
        self.cold['candidates'][0]['details']['menu_state'] = 'local_settings_choice_list'
        self.save()
        attempt, = self.audit()['attempts']
        self.assertEqual((attempt['status'], attempt['code']), ('unsupported', 'message_content_correspondence_unavailable'))
        self.assertEqual(attempt['message_content_correspondence'], 'unavailable')

    def test_short_explicit_repeat_cannot_be_bound_to_an_automatic_publication(self):
        key = f'{self.key}:{"1" * 32}'
        for event in (self.prep, self.submit, self.started, self.finished):
            event['key'] = key
        self.save()
        attempt, = self.audit()['attempts']
        self.assertEqual((attempt['status'], attempt['code']), ('unsupported', 'explicit_repeat_correspondence_unavailable'))

    def test_legacy_connection_suffix_requires_exact_formatted_chunk(self):
        self.cold['candidates'][0]['details']['menu_state'] = 'supported_help'
        published = self.rows[2][1]
        description = ' '.join(['a'] * 71)
        status = "Can't connect to Frontier servers"
        published['context_texts'] = [['description', description + '\r\r' + status]]
        key = f'{self.key}:{"1" * 32}'
        for event in (self.prep, self.submit, self.started, self.finished):
            event['key'] = key
        self.prep['text'] = status
        self.save()
        attempt, = self.audit()['attempts']
        self.assertEqual(attempt['message_content_correspondence'], {
            'format': 'legacy_connection_suffix_format', 'chunk_indices': [2], 'format_chunk_count': 2})
        self.prep['text'] = 'connect to Frontier servers'
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'prepared_text_mismatch')

    def test_help_heading_and_description_can_be_independently_certified(self):
        self.cold['candidates'][0]['details']['menu_state'] = 'supported_help'
        published = self.rows[2][1]
        published['context_texts'] = [['description', 'Exact help text.']]
        key = f'{self.key}:{"1" * 32}'
        for event in (self.prep, self.submit, self.started, self.finished):
            event['key'] = key
        for index, part in enumerate(('Continue', '설명: Exact help text.'), 1):
            self.prep['text'] = part
            self.save()
            attempt, = self.audit()['attempts']
            self.assertEqual(attempt['message_content_correspondence'], {
                'format': 'help_heading_then_description', 'chunk_indices': [index],
                'format_chunk_count': 2})
        self.prep['text'] = 'Exact help text.'
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'prepared_text_mismatch')

        for event in (self.prep, self.submit, self.started, self.finished):
            event['key'] = self.key
        self.prep['text'] = 'Continue, 설명: Exact help text.'
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['message_content_correspondence'], {
            'format': 'current_format', 'chunk_indices': [1], 'format_chunk_count': 1})

    def test_cutoff_is_compared_by_monotonic_time_even_when_written_after_finish(self):
        cutoff = {'epoch': 2, 'cutoff_ns': self.start + 440_000_000}
        self.rows.append(('current_menu_input_epoch', cutoff))
        self.save()
        attempt, = self.audit()['attempts']
        self.assertEqual(attempt['code'], 'input_cutoff_invalidated_certificate')
        self.assertEqual(attempt['input_cutoff_seqs'], [6])
        cutoff['cutoff_ns'] = self.start + 500_000_000
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'input_cutoff_shares_callback_timestamp')
        cutoff['cutoff_ns'] = self.start + 510_000_000
        self.save()
        self.assertEqual(self.audit()['counts'], {'completed': 1})

    def test_stop_or_expiry_before_leading_mark_conflicts_with_transport_completion(self):
        cancellation = {'key': self.key, 'token': self.token, 'reason': 'expired_native',
                        'event_observed_monotonic_ns': self.start + 440_000_000, 'start_mark_received': False,
                        'lease_issued_at': self.lease.issued_at}
        self.rows.insert(-2, ('speech_cancel_requested', cancellation))
        for reason in ('expired_native', 'stop'):
            with self.subTest(reason=reason):
                cancellation['reason'] = reason
                self.save()
                attempt, = self.audit()['attempts']
                self.assertEqual(attempt['code'], 'speech_revoked_before_start')
                self.assertTrue(attempt['transport_completion_verified'])
        cancellation['event_observed_monotonic_ns'] = self.start + 510_000_000
        self.started['event_observed_monotonic_ns'] = self.start + 520_000_000
        self.save()
        self.assertEqual(self.audit()['attempts'][0]['code'], 'speech_revoked_before_start')
        cancellation['reason'] = 'higher_priority'
        self.save()
        self.assertEqual(self.audit()['counts'], {'completed': 1})
