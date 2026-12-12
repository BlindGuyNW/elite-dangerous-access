import copy
import ctypes
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from elite_access import process_control, runtime_manager


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name).resolve()
        self.session = self.project / 'runtime/sessions/fixture-session'
        self.session.mkdir(parents=True)
        self.runner = {'pid': 999, 'creation': 100, 'path': str(self.project / 'python.exe')}
        self.launcher = {'pid': 12, 'creation': 20, 'path': str(self.project / 'launcher.exe')}
        self.game = {'pid': 42, 'creation': 200, 'path': str(self.project / 'game.exe')}
        self.alive = True
        self.game_alive = False
        self.terminated, self.released, self.desktop_calls = [], [], []
        self.witnesses, self.witness_probes = [], []
        self.witness_results = []
        self.witness_open_error = self.witness_probe_error = self.witness_close_error = None
        self.game_exit_code = 0
        self.state = {'session_id': 'fixture-session', 'session_directory': str(self.session),
                      'runner': self.runner, 'launch_token': 'a' * 32, 'phase': 'observing',
                      'updated_at': (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat(),
                      'game': None, 'game_owned': False, 'held_keys': [], 'input_in_flight': None,
                      'last_error': None}
        config = {'project': str(self.project), 'session_id': 'fixture-session',
                  'launch_token': 'a' * 32, 'background': True}
        runtime_manager.atomic_json(self.session / 'config.json', config)
        self.manifest = {'schema': 1, 'project': str(self.project), 'session_id': 'fixture-session',
                         'runner': self.runner, 'launch_token': 'a' * 32,
                         'config_sha256': runtime_manager.sha256(self.session / 'config.json'),
                         'argv': [self.runner['path'], str(self.project / 'research.py'), '_worker', str(self.session / 'config.json')]}
        runtime_manager.atomic_json(self.session / 'launch.json', self.manifest)
        owner = self

        class FakeGuard:
            def __init__(self, target, stop):
                self.target, self.held = target, []

            def release_all(self):
                owner.released.extend(self.held)
                self.held = []

        class FakeDesktop:
            def __init__(self, project):
                pass

            def call(self, action, target):
                owner.desktop_calls.append((action, target))
                owner.game_alive = False
                return {'requested': True}

        class FakeExitWitness:
            def __init__(self, target):
                if owner.witness_open_error:
                    raise owner.witness_open_error
                self.identity, self.closed = copy.deepcopy(target), False
                owner.witnesses.append(self)

            def probe(self):
                owner.witness_probes.append(self)
                if owner.witness_probe_error:
                    raise owner.witness_probe_error
                if owner.witness_results:
                    return copy.deepcopy(owner.witness_results.pop(0))
                return {'identity': self.identity, 'status': 'running' if owner.game_alive else 'exited',
                        'running': owner.game_alive, 'method': 'verified_handle_wait',
                        'handle_verified': True, 'signaled': not owner.game_alive,
                        'exit_code': None if owner.game_alive else owner.game_exit_code}

            def close(self):
                if owner.witness_close_error:
                    raise owner.witness_close_error
                self.closed = True

        def terminate(target, **kwargs):
            owner.terminated.append(target)
            if target['pid'] == owner.runner['pid']:
                owner.alive = False
            return True

        self.patches = [
            patch.object(runtime_manager, 'read_state', side_effect=lambda project: {**copy.deepcopy(self.state), 'running': self.alive}),
            patch.object(runtime_manager, 'same_process', side_effect=lambda item: self.alive if item['pid'] == 999 else self.game_alive if item['pid'] == 42 else True),
            patch.object(runtime_manager, 'worker_command_line_matches', return_value=True),
            patch.object(runtime_manager, 'terminate_verified', side_effect=terminate),
            patch.object(runtime_manager, 'processes', return_value=[]),
            patch.object(runtime_manager, 'InputGuard', FakeGuard),
            patch.object(runtime_manager, 'Desktop', FakeDesktop),
            patch.object(runtime_manager, 'ProcessExitWitness', FakeExitWitness),
            patch.object(runtime_manager, 'LATE_START_TIMEOUT', .2),
        ]
        for item in self.patches:
            item.start()
        self.addCleanup(lambda: [item.stop() for item in reversed(self.patches)])

    def owned_game(self):
        self.game_alive = True
        self.state.update(game=self.game, game_owned=True)
        self.state['launch'] = {'id': 'play-id', 'launcher': self.launcher, 'requested_filetime': 150,
                                'preexisting_games': [], 'executable': self.game['path']}
        self.state['game_provenance'] = {'verified': True, 'parent_link_verified': True,
                                        'game': self.game, 'launcher': self.launcher, 'launch_id': 'play-id',
                                        'ancestry': [{**self.launcher, 'child_pid': 42}]}

    def saved_state(self):
        return json.loads((self.session / 'state.json').read_text(encoding='utf-8'))

    def exit_observation(self, status='running', exit_code=None):
        return {'identity': self.game.copy(), 'status': status,
                'running': {'running': True, 'exited': False, 'unknown': None}[status],
                'method': 'verified_handle_wait', 'handle_verified': True,
                'signaled': {'running': False, 'exited': True, 'unknown': None}[status],
                'exit_code': exit_code}

    def test_stale_owned_worker_is_terminated_and_recovery_is_recorded(self):
        result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(self.terminated, [self.runner])
        self.assertTrue(result['worker_terminated'])
        self.assertEqual(result['status'], 'recovered')
        self.assertTrue((self.session / 'stop.json').is_file())
        saved = json.loads((self.project / 'runtime/active.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['last_error'], 'unresponsive_worker_recovered')

    def test_recent_heartbeat_is_not_force_terminated(self):
        self.state['updated_at'] = runtime_manager.now()
        with self.assertRaisesRegex(RuntimeError, '응답'):
            runtime_manager.recover(self.project, grace=0)
        self.assertEqual(self.terminated, [])

    def test_missing_or_mismatched_launch_record_never_terminates(self):
        self.manifest['runner'] = {**self.runner, 'creation': 101}
        runtime_manager.atomic_json(self.session / 'launch.json', self.manifest)
        with self.assertRaises(RuntimeError):
            runtime_manager.recover(self.project, grace=0)
        self.assertEqual(self.terminated, [])

    def test_worker_command_line_must_name_this_project_and_config(self):
        with patch.object(runtime_manager, 'worker_command_line_matches', return_value=False):
            with self.assertRaisesRegex(RuntimeError, '명령행'):
                runtime_manager.recover(self.project, grace=0)
        self.assertEqual(self.terminated, [])

    def test_resumed_heartbeat_after_command_line_read_cancels_force(self):
        def resumes(*args):
            self.state['updated_at'] = runtime_manager.now()
            return True
        with patch.object(runtime_manager, 'worker_command_line_matches', side_effect=resumes):
            with self.assertRaisesRegex(RuntimeError, '다시 응답'):
                runtime_manager.recover(self.project, grace=0)
        self.assertEqual(self.terminated, [])

    def test_dead_worker_is_not_terminated_again(self):
        self.alive = False
        result = runtime_manager.recover(self.project, grace=0)
        self.assertFalse(result['worker_terminated'])
        self.assertEqual(self.terminated, [])

    def test_owned_input_is_released_and_owned_game_gets_only_normal_close(self):
        self.owned_game()
        self.state['input_in_flight'] = {'target': self.game, 'keys': ['Key_LeftShift', 'Key_A']}
        result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(self.released, ['Key_LeftShift', 'Key_A'])
        self.assertEqual(self.desktop_calls, [('close', self.game)])
        self.assertEqual(self.terminated, [self.runner])
        self.assertEqual(result['keys_released'], 2)
        self.assertFalse(result['game_still_running'])
        self.assertEqual(len(self.witnesses), 1)
        self.assertEqual(self.witness_probes, [self.witnesses[0], self.witnesses[0]])
        self.assertTrue(self.witnesses[0].closed)
        self.assertTrue(result['game_observation']['normal_exit_verified'])
        self.assertEqual(result['game_observation']['exit_code'], 0)

    def test_invalid_input_owner_does_not_force_terminate(self):
        self.owned_game()
        self.state['input_in_flight'] = {'target': {**self.game, 'creation': 999}, 'keys': ['Key_A']}
        with self.assertRaisesRegex(RuntimeError, '입력 소유'):
            runtime_manager.recover(self.project, grace=0)
        self.assertEqual(self.terminated, [])
        self.assertEqual(self.released, [])

    def test_borrowed_game_is_left_running(self):
        self.game_alive = True
        self.state['game'] = self.game
        result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(self.desktop_calls, [])
        self.assertTrue(result['game_still_running'])

    def test_claimed_game_without_parent_proof_is_not_closed(self):
        self.owned_game()
        self.state['game_provenance']['ancestry'][0]['creation'] = 201
        result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(self.desktop_calls, [])
        self.assertEqual(result['status'], 'needs_attention')
        self.assertTrue(result['game_cleanup_refused'])

    def test_only_exact_owned_desktop_helper_is_terminated(self):
        owned = {'pid': 500, 'creation': 300, 'path': str(self.project / 'build/runner/desktop-helper.exe')}
        other = {**owned, 'pid': 600}
        with patch.object(runtime_manager, 'processes', return_value=[owned, other]), \
                patch.object(runtime_manager, 'process_ancestry', side_effect=lambda target: [self.runner] if target['pid'] == 500 else []):
            result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(self.terminated, [owned, self.runner])
        self.assertEqual(result['helpers_terminated'], 1)

    def test_recovery_does_not_follow_a_session_path_outside_project(self):
        self.state['session_directory'] = str(self.project.parent)
        with self.assertRaisesRegex(RuntimeError, '세션 경로'):
            runtime_manager.recover(self.project, grace=0)
        self.assertEqual(self.terminated, [])

    def test_changed_config_cannot_authorize_worker_termination(self):
        config_path = self.session / 'config.json'
        config = json.loads(config_path.read_text(encoding='utf-8'))
        config['observe_existing'] = True
        runtime_manager.atomic_json(config_path, config)
        with self.assertRaisesRegex(RuntimeError, '소유 기록'):
            runtime_manager.recover(self.project, grace=0)
        self.assertEqual(self.terminated, [])

    def test_pending_launch_after_worker_death_is_identified_before_close(self):
        self.owned_game()
        self.state['game'] = None
        self.state['game_owned'] = False
        self.state.pop('game_provenance')
        self.alive = False
        checks = []

        def late_game(name):
            if name == 'EliteDangerous64.exe':
                checks.append(name)
                return [] if len(checks) == 1 else [self.game]
            return []

        with patch.object(runtime_manager, 'processes', side_effect=late_game), \
                patch.object(runtime_manager, 'process_ancestry', return_value=[{**self.launcher, 'child_pid': 42}]):
            result = runtime_manager.recover(self.project, grace=0)
        self.assertGreaterEqual(len(checks), 2)
        self.assertEqual(self.desktop_calls, [('close', self.game)])
        self.assertFalse(result['game_still_running'])
        self.assertEqual(self.terminated, [])

    def test_absent_game_records_only_lookup_and_preserves_original_failure(self):
        self.owned_game()
        self.alive = self.game_alive = False
        original = self.exit_observation()
        self.state.update(phase='failed', game_exit=copy.deepcopy(original), close_requested=True,
                          last_error='normal_exit_not_confirmed: running',
                          exit_verification_error='normal_exit_not_confirmed: running')
        result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(result['status'], 'recovered')
        self.assertTrue(result['resource_cleanup_complete'])
        self.assertFalse(result['game_still_running'])
        observation = result['game_observation']
        self.assertEqual(observation['status'], 'not_observed')
        self.assertEqual(observation['method'], 'identity_lookup')
        self.assertFalse(observation['identity_found'])
        self.assertIsNone(observation['running'])
        self.assertIsNone(observation['exit_code'])
        self.assertIsNone(observation['signaled'])
        self.assertFalse(observation['normal_exit_verified'])
        self.assertEqual(self.witnesses, [])
        self.assertEqual(self.desktop_calls, [])
        saved = self.saved_state()
        self.assertEqual(saved['game_exit'], original)
        self.assertEqual(saved['last_error'], self.state['last_error'])
        self.assertEqual(saved['exit_verification_error'], self.state['exit_verification_error'])
        self.assertEqual(saved['phase'], 'failed')
        self.assertEqual(saved['recovery']['game_observation'], observation)

    def test_forced_worker_recovery_does_not_replace_existing_error(self):
        self.state['last_error'] = 'original_storage_failure'
        result = runtime_manager.recover(self.project, grace=0)
        self.assertTrue(result['worker_terminated'])
        self.assertEqual(self.saved_state()['last_error'], 'original_storage_failure')
        self.assertEqual(self.saved_state()['phase'], 'failed')

    def test_new_witness_exit_does_not_overwrite_prior_worker_observation(self):
        self.owned_game()
        self.alive = False
        original = self.exit_observation()
        self.state.update(phase='failed', game_exit=copy.deepcopy(original),
                          last_error='normal_exit_not_confirmed: running')
        result = runtime_manager.recover(self.project, grace=0)
        self.assertTrue(result['resource_cleanup_complete'])
        self.assertTrue(result['game_observation']['normal_exit_verified'])
        self.assertEqual(result['game_observation']['status'], 'exited')
        self.assertEqual(result['game_observation']['scope'], 'recovery_after_worker_stopped')
        self.assertTrue(result['game_exit_witness_closed'])
        saved = self.saved_state()
        self.assertEqual(saved['phase'], 'failed')
        self.assertEqual(saved['game_exit'], original)
        self.assertEqual(saved['last_error'], self.state['last_error'])

    def test_observed_nonzero_exit_is_cleanup_success_but_not_normal_exit(self):
        self.owned_game()
        self.alive = False
        self.game_exit_code = 0xc0000005
        result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(result['status'], 'recovered')
        self.assertTrue(result['resource_cleanup_complete'])
        self.assertEqual(result['game_observation']['exit_code'], 0xc0000005)
        self.assertFalse(result['game_observation']['normal_exit_verified'])
        self.assertEqual(self.saved_state()['phase'], 'failed')

    def test_witness_open_failure_is_unknown_and_prevents_close(self):
        self.owned_game()
        self.witness_open_error = PermissionError('access denied')
        result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(result['status'], 'needs_attention')
        self.assertFalse(result['resource_cleanup_complete'])
        self.assertEqual(result['game_observation']['status'], 'unknown')
        self.assertTrue(result['game_observation']['identity_found'])
        self.assertFalse(result['game_observation']['handle_verified'])
        self.assertFalse(result['game_observation']['normal_exit_verified'])
        self.assertIsNone(result['game_still_running'])
        self.assertEqual(self.desktop_calls, [])

    def test_witness_probe_failure_is_unknown_and_closes_only_the_witness(self):
        self.owned_game()
        self.witness_probe_error = OSError('wait failed')
        result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(result['status'], 'needs_attention')
        self.assertEqual(result['game_observation']['status'], 'unknown')
        self.assertIsNone(result['game_observation']['exit_code'])
        self.assertTrue(result['game_exit_witness_closed'])
        self.assertTrue(self.witnesses[0].closed)
        self.assertEqual(self.desktop_calls, [])

    def test_process_disappearing_from_lookup_does_not_override_live_witness(self):
        self.owned_game()
        self.witness_results = [self.exit_observation(), self.exit_observation()]
        result = runtime_manager.recover(self.project, grace=0, close_timeout=0)
        # The normal-close fake made subsequent PID lookups false. The exact
        # witness still says running, so cleanup is not promoted to success.
        self.assertFalse(self.game_alive)
        self.assertTrue(result['game_still_running'])
        self.assertEqual(result['status'], 'needs_attention')
        self.assertEqual(result['game_observation']['status'], 'running')
        self.assertFalse(result['game_observation']['normal_exit_verified'])
        self.assertEqual(len(self.witnesses), 1)

    def test_signaled_without_exit_code_remains_unknown(self):
        self.owned_game()
        unknown = self.exit_observation('unknown')
        unknown.update(signaled=True, error='exit_code_unavailable')
        self.witness_results = [self.exit_observation(), unknown]
        result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(result['status'], 'needs_attention')
        self.assertIsNone(result['game_still_running'])
        self.assertEqual(result['game_observation']['status'], 'unknown')
        self.assertTrue(result['game_observation']['signaled'])
        self.assertIsNone(result['game_observation']['exit_code'])
        self.assertFalse(result['game_observation']['normal_exit_verified'])

    def test_exit_before_close_keeps_exact_code_without_claiming_normal_request(self):
        self.owned_game()
        self.alive = False
        self.witness_results = [self.exit_observation('exited', 0)]
        result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(result['status'], 'recovered')
        self.assertEqual(result['game_observation']['exit_code'], 0)
        self.assertFalse(result['game_observation']['normal_exit_verified'])
        self.assertFalse(result['game_close_requested'])
        self.assertEqual(self.desktop_calls, [])

    def test_witness_close_failure_is_separate_from_exit_evidence(self):
        self.owned_game()
        self.witness_close_error = OSError('close handle failed')
        result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(result['status'], 'needs_attention')
        self.assertFalse(result['resource_cleanup_complete'])
        self.assertFalse(result['game_exit_witness_closed'])
        self.assertEqual(result['game_observation']['status'], 'exited')
        self.assertEqual(result['game_observation']['exit_code'], 0)
        self.assertIn('exit_witness_close_failed', result['game_cleanup_error'])

    def test_normal_close_error_is_recorded_and_witness_released(self):
        self.owned_game()
        with patch.object(runtime_manager, 'Desktop') as desktop:
            desktop.return_value.call.side_effect = RuntimeError('close request failed')
            result = runtime_manager.recover(self.project, grace=0)
        self.assertEqual(result['status'], 'needs_attention')
        self.assertFalse(result['game_close_requested'])
        self.assertEqual(result['game_observation']['status'], 'unknown')
        self.assertFalse(result['game_observation']['normal_exit_verified'])
        self.assertTrue(result['game_exit_witness_closed'])


@unittest.skipUnless(process_control.os.name == 'nt', 'Windows native process primitives')
class ProcessControlTests(unittest.TestCase):
    def test_windows_quoted_arguments_round_trip(self):
        import subprocess
        argv = [r'C:\Program Files\Python\python.exe', r'C:\테스트 폴더\research.py', '_worker', r'C:\테스트 폴더\session\config.json']
        self.assertEqual(process_control.split_windows_command_line(subprocess.list2cmdline(argv)), argv)

    def fake_kernel(self, creation):
        def times(handle, created, *args):
            created._obj.dwLowDateTime = creation
            return 1

        def image(handle, flags, output, size):
            output.value = r'C:\fixture\python.exe'
            return 1

        def exit_code(handle, output):
            output._obj.value = 259
            return 1

        return SimpleNamespace(OpenProcess=Mock(return_value=0x123456789), CloseHandle=Mock(),
                               GetProcessTimes=Mock(side_effect=times), QueryFullProcessImageNameW=Mock(side_effect=image),
                               GetExitCodeProcess=Mock(side_effect=exit_code), TerminateProcess=Mock(return_value=1),
                               WaitForSingleObject=Mock(return_value=0))

    def test_recycled_pid_is_rejected_on_the_open_handle(self):
        kernel = self.fake_kernel(222)
        target = {'pid': 999, 'creation': 111, 'path': r'C:\fixture\python.exe'}
        with patch.object(process_control.win, 'kernel', kernel):
            with self.assertRaisesRegex(RuntimeError, '신원이 변경'):
                process_control.terminate_verified(target)
        kernel.TerminateProcess.assert_not_called()
        kernel.CloseHandle.assert_called_once_with(0x123456789)

    def test_verified_handle_is_waited_and_closed_after_termination(self):
        kernel = self.fake_kernel(111)
        target = {'pid': 999, 'creation': 111, 'path': r'C:\fixture\python.exe'}
        with patch.object(process_control.win, 'kernel', kernel):
            self.assertTrue(process_control.terminate_verified(target, timeout=1))
        kernel.TerminateProcess.assert_called_once_with(0x123456789, 1)
        kernel.WaitForSingleObject.assert_called_once_with(0x123456789, 1000)
        kernel.CloseHandle.assert_called_once_with(0x123456789)


if __name__ == '__main__':
    unittest.main()
