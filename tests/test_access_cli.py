from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from elite_access import access_cli, i18n, runtime_manager as common
from elite_access.runtime import ProductWorker


class AccessCliTests(unittest.TestCase):
    def setUp(self):
        self._lang_ctx = i18n.use_language('ko')
        self._lang_ctx.__enter__()
        self.addCleanup(self._lang_ctx.__exit__, None, None, None)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.session = self.project / 'runtime/sessions/product-test'
        self.state = {'mode': 'product', 'session_id': 'product-test', 'session_directory': str(self.session),
                      'phase': 'product_stopped', 'generation': 2, 'running': True, 'product_running': False,
                      'updated_at': common.now(), 'game_still_running': True}
        common.atomic_json(self.session / 'state.json', self.state)

    def test_start_selects_product_and_does_not_request_research_observe_existing(self):
        with patch.object(access_cli, 'start', return_value={}) as start, redirect_stdout(io.StringIO()):
            self.assertEqual(access_cli.main(['--project', str(self.project), 'start']), 0)
        start.assert_called_once_with(self.project.resolve(), mode='product', install_root=None, nvda_dll=None)

    def test_authentication_failure_preserves_concrete_user_action(self):
        status = access_cli._status_from_state({**self.state, 'running': False, 'phase': 'failed',
            'required_user_action': 'launcher_login', 'last_error': 'launcher_authentication_required'})
        self.assertEqual(status['required_user_action'], 'launcher_login')
        self.assertIn('직접 로그인', status['text'])
        self.assertFalse(status['running'])

    def test_public_commands_exclude_research_and_addresses(self):
        with redirect_stdout(io.StringIO()) as output, self.assertRaises(SystemExit) as done:
            access_cli.main(['--help'])
        self.assertEqual(done.exception.code, 0)
        self.assertIn('{start,stop,restart,status,preset,gui}', output.getvalue())
        for command in ('action', 'capture', 'ui-event', 'observe', 'replay', 'recover'):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                access_cli.main([command])
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            access_cli.main(['start', '--observe-existing'])

    def test_restart_stops_living_worker_and_starts_fresh_product_session(self):
        active = {**self.state, 'phase': 'product_observing', 'running': True}
        closed = {**self.state, 'phase': 'closed', 'running': False}
        queued = {'queued': 'b' * 32, 'session_id': 'product-test'}
        with patch.object(access_cli, 'read_state', side_effect=[active, closed]), \
             patch.object(access_cli, 'send_command', return_value=queued) as send, \
             patch.object(access_cli, 'wait_receipt', return_value={**queued, 'receipt': {'success': True}}) as wait, \
             patch.object(access_cli, 'start', return_value={'phase': 'product_observing', 'running': True}) as start, \
             redirect_stdout(io.StringIO()) as out:
            self.assertEqual(access_cli.main(['--project', str(self.project), 'restart']), 0)
        send.assert_called_once_with(self.project.resolve(), {'kind': 'stop'}, mode='product')
        wait.assert_called_once()
        start.assert_called_once_with(self.project.resolve(), mode='product', install_root=None, nvda_dll=None)
        self.assertEqual(json.loads(out.getvalue())['phase'], 'product_observing')

    def test_gui_command_invokes_launcher_window_main(self):
        with patch('elite_access.launcher_window.main', return_value=0) as gui_main:
            self.assertEqual(access_cli.main(['--project', str(self.project), 'gui']), 0)
        gui_main.assert_called_once_with(['--project', str(self.project.resolve())])

    def test_normal_stop_routes_to_product_and_waits_for_receipt(self):
        state = {**self.state, 'phase': 'product_observing'}
        queued = {'queued': 'a' * 32, 'session_id': 'product-test'}
        with patch.object(access_cli, 'read_state', return_value=state), \
             patch.object(access_cli, 'send_command', return_value=queued) as send, \
             patch.object(access_cli, 'wait_receipt', return_value={**queued, 'receipt': {'success': True}}) as wait, \
             redirect_stdout(io.StringIO()):
            self.assertEqual(access_cli.main(['--project', str(self.project), 'stop']), 0)
        send.assert_called_once_with(self.project.resolve(), {'kind': 'stop'}, mode='product')
        wait.assert_called_once()

    def test_stop_is_idempotent_for_living_stopped_broker(self):
        with patch.object(access_cli, 'read_state', return_value=self.state), \
             patch.object(access_cli, 'send_command') as send, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(access_cli.main(['--project', str(self.project), 'stop']), 0)
        send.assert_not_called()
        value = json.loads(output.getvalue())
        self.assertTrue(value['already_stopped'])
        self.assertTrue(value['broker_running'])
        self.assertFalse(value['running'])

    def test_cleanup_failure_receipt_is_not_successful_cli_exit(self):
        with patch.object(access_cli, 'start', return_value={'queued': 'a' * 32}), \
             patch.object(access_cli, 'wait_receipt', return_value={'receipt': {'success': False}}), \
             redirect_stdout(io.StringIO()):
            self.assertEqual(access_cli.main(['start']), 1)

    def test_stale_stopped_state_still_sends_stop_to_the_current_broker(self):
        stale = {**self.state, 'updated_at': '2020-01-01T00:00:00+00:00'}
        queued = {'queued': 'a'*32, 'session_id': 'product-test'}
        accepted = {**queued, 'receipt': {'success': True, 'stop_requested': True,
                    'cleanup_complete': False, 'cleanup_pending': True}}
        with patch.object(access_cli, 'read_state', return_value=stale), \
                patch.object(access_cli, 'send_command', return_value=queued) as send, \
                patch.object(access_cli, 'wait_receipt', return_value=accepted), \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(access_cli.main(['--project', str(self.project), 'stop']), 0)
        send.assert_called_once_with(self.project.resolve(), {'kind': 'stop'}, mode='product')
        self.assertNotIn('already_stopped', json.loads(output.getvalue()))

    def test_status_does_not_claim_a_stale_running_snapshot_is_current(self):
        state = {**self.state, 'updated_at': '2020-01-01T00:00:00+00:00', 'product_running': True}
        with patch.object(access_cli, 'read_state', return_value=state):
            result = access_cli.product_status(self.project)
        self.assertIsNone(result['running'])
        self.assertFalse(result['state_current'])
        self.assertTrue(result['broker_running'])

    def test_only_current_error_free_cleanup_pending_is_not_failure_exit(self):
        base = {**self.state, 'phase': 'product_recovery_required', 'cleanup_state': 'pending',
                'cleanup_pending': True, 'last_error': None,
                'menu_acquisition': {'ready': False, 'state': 'stopping'}}
        for change, code in (({}, 0), ({'cleanup_state': 'failed'}, 1),
                             ({'last_error': 'fixture failure'}, 1),
                             ({'updated_at': '2020-01-01T00:00:00+00:00'}, 1)):
            with patch.object(access_cli, 'read_state', return_value={**base, **change}), \
                    redirect_stdout(io.StringIO()) as output:
                self.assertEqual(access_cli.main(['--project', str(self.project), 'status']), code)
            status = json.loads(output.getvalue())
            self.assertFalse(status['menu_acquisition']['ready'])
            if not change:
                self.assertIn('정리하고', status['text'])
                self.assertTrue(status['cleanup_pending'])

    def test_client_cannot_send_research_commands_to_product(self):
        with patch.object(common, 'read_state', return_value=self.state):
            for kind in ('stop', 'key', 'capture', 'ui-event', 'observation', 'announce'):
                with self.assertRaisesRegex(RuntimeError, '명령 채널'):
                    common.send_command(self.project, {'kind': kind})
            for kind in ('key', 'capture', 'ui-event', 'observation', 'close'):
                with self.assertRaisesRegex(RuntimeError, '연구 입력'):
                    common.send_command(self.project, {'kind': kind}, mode='product')
        self.assertFalse((self.session / 'commands').exists())

    def test_product_resume_uses_current_worker_and_generation_not_launch(self):
        with patch.object(common, 'read_state', return_value=self.state), \
             patch.object(common.subprocess, 'Popen') as spawn:
            result = common.start(self.project, mode='product')
        spawn.assert_not_called()
        command = json.loads((self.session / 'commands' / (result['queued'] + '.json')).read_text(encoding='utf-8'))
        self.assertEqual(command['kind'], 'resume')
        self.assertEqual(command['generation'], 2)
        self.assertEqual(command['mode'], 'product')

    def test_research_start_and_recovery_cannot_take_product_owner(self):
        with patch.object(common, 'read_state', return_value=self.state), \
             patch.object(common.subprocess, 'Popen') as spawn:
            with self.assertRaises(RuntimeError):
                common.start(self.project)
            with self.assertRaisesRegex(RuntimeError, '제품 보유 관리자'):
                common.recover(self.project)
        spawn.assert_not_called()
        self.assertFalse((self.session / 'stop.json').exists())

    def test_product_stop_cannot_stop_a_research_session(self):
        with patch.object(common, 'read_state', return_value={**self.state, 'mode': 'research'}):
            with self.assertRaisesRegex(RuntimeError, '명령 채널'):
                common.send_command(self.project, {'kind': 'stop'}, mode='product')

    def test_private_worker_dispatches_product_without_entering_research_setup(self):
        config = {'mode': 'product', 'project': str(self.project), 'session_id': 'fixture'}
        with patch('elite_access.runtime.run_product_worker') as worker, patch.object(common, 'Desktop') as desktop:
            common.run_worker(config)
        worker.assert_called_once_with(config)
        desktop.assert_not_called()

    def test_english_status_spoken_status_and_cli_help_parity(self):
        with i18n.use_language('en'):
            idle = access_cli._status_from_state({'phase': 'idle', 'running': False})
            self.assertEqual(idle['text'], 'The accessibility runner is stopped.')
            research = access_cli._status_from_state({'mode': 'research', 'running': True})
            self.assertEqual(research['text'], 'The research runner is currently in use.')

            observing = access_cli._status_from_state({
                **self.state,
                'phase': 'product_observing',
                'product_running': True,
                'nvda': 'available',
                'menus': {'current_focus_available': True},
            })
            self.assertEqual(observing['text'], 'The accessibility runner is connected.')
            self.assertEqual(
                access_cli._spoken_status(observing),
                'The accessibility runner is connected. Current menu items are readable.',
            )

            self.assertIn(
                'Not connected to NVDA.',
                access_cli._spoken_status({**observing, 'nvda': 'unavailable'}),
            )
            self.assertIn(
                'delivering speech to NVDA',
                access_cli._spoken_status({**observing, 'nvda': 'delivery_failed'}),
            )
            self.assertIn(
                'Could not identify the current menu item.',
                access_cli._spoken_status({**observing, 'menus': {'reason': 'home_no_named_focus'}}),
            )
            self.assertIn(
                'No readable menu was found right now.',
                access_cli._spoken_status({**observing, 'menus': {'reason': 'registered_target_root_absent'}}),
            )
            self.assertIn(
                'Checking the current menu item.',
                access_cli._spoken_status({**observing, 'menus': {}}),
            )

            login_status = access_cli._status_from_state({
                **self.state,
                'running': False,
                'phase': 'failed',
                'required_user_action': 'launcher_login',
            })
            self.assertIn('Sign in directly through the launcher', login_status['text'])

            pending = access_cli._status_from_state({
                **self.state,
                'phase': 'product_recovery_required',
                'cleanup_state': 'pending',
                'cleanup_pending': True,
            })
            self.assertIn('Cleaning up collection tasks.', pending['text'])

            stale = access_cli._status_from_state({
                **self.state,
                'updated_at': '2020-01-01T00:00:00+00:00',
            })
            self.assertIn('Could not confirm the latest status', stale['text'])

            with redirect_stdout(io.StringIO()) as help_out, self.assertRaises(SystemExit) as done:
                access_cli.main(['--help'])
            self.assertEqual(done.exception.code, 0)
            help_text = help_out.getvalue()
            self.assertIn('Elite Dangerous Accessibility Runner', help_text)
            self.assertIn('window-only wxPython accessibility launcher', help_text)

    def test_heartbeat_freshness_window_accepts_healthy_interval_and_fails_closed_when_expired(self):
        self.assertGreater(access_cli.STATE_FRESHNESS_WINDOW_S, ProductWorker.HEARTBEAT_PUBLISH_INTERVAL_S)
        self.assertAlmostEqual(
            access_cli.STATE_FRESHNESS_WINDOW_S,
            max(3.0, float(ProductWorker.HEARTBEAT_PUBLISH_INTERVAL_S) + access_cli.STATE_FRESHNESS_MARGIN_S),
        )

        now_utc = datetime.now(timezone.utc)
        healthy_stamp = (now_utc - timedelta(seconds=4.9)).isoformat()
        expired_stamp = (now_utc - timedelta(seconds=access_cli.STATE_FRESHNESS_WINDOW_S + 1.0)).isoformat()
        future_stamp = (now_utc + timedelta(seconds=2.0)).isoformat()

        for lang, ok_text, stale_text in (
            ('ko', '접근성 실행기가 연결되어 있습니다.', '최신 상태를 확인하지 못했습니다'),
            ('en', 'The accessibility runner is connected.', 'Could not confirm the latest status'),
        ):
            with self.subTest(lang=lang), i18n.use_language(lang):
                healthy_state = {
                    **self.state,
                    'phase': 'product_observing',
                    'product_running': True,
                    'updated_at': healthy_stamp,
                }
                healthy = access_cli._status_from_state(healthy_state)
                self.assertTrue(healthy['state_current'])
                self.assertTrue(healthy['running'])
                self.assertEqual(healthy['text'], ok_text)

                expired = access_cli._status_from_state({**healthy_state, 'updated_at': expired_stamp})
                self.assertFalse(expired['state_current'])
                self.assertIsNone(expired['running'])
                self.assertIn(stale_text, expired['text'])

                future = access_cli._status_from_state({**healthy_state, 'updated_at': future_stamp})
                self.assertFalse(future['state_current'])
                self.assertIsNone(future['running'])
                self.assertIn(stale_text, future['text'])

        # Idempotent `access stop` also honors the heartbeat freshness window at 4.9s age.
        stopped_healthy = {**self.state, 'updated_at': healthy_stamp}
        with patch.object(access_cli, 'read_state', return_value=stopped_healthy), \
             patch.object(access_cli, 'send_command') as send, \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(access_cli.main(['--project', str(self.project), 'stop']), 0)
        send.assert_not_called()
        payload = json.loads(output.getvalue())
        self.assertTrue(payload['already_stopped'])
        self.assertTrue(payload['state_current'])

    def test_heartbeat_interval_leaves_multi_beat_margin_inside_freshness_window(self):
        self.assertLessEqual(ProductWorker.HEARTBEAT_PUBLISH_INTERVAL_S, 2.5)
        self.assertGreaterEqual(
            access_cli.STATE_FRESHNESS_WINDOW_S / ProductWorker.HEARTBEAT_PUBLISH_INTERVAL_S,
            3.0,
        )

    def test_stop_wait_receipt_returns_promptly_when_broker_closes_cleanly_in_ko_and_en(self):
        cmd_id = 'c' * 32
        queued = {'queued': cmd_id, 'session_id': 'product-test', 'acknowledgement': 'queued_only'}
        closed_state = {
            **self.state,
            'phase': 'closed',
            'running': False,
            'product_running': False,
            'cleanup_state': 'complete',
            'cleanup_pending': False,
            'last_error': None,
            'updated_at': common.now(),
        }
        common.atomic_json(self.session / 'state.json', closed_state)

        for lang in ('ko', 'en'):
            with self.subTest(lang=lang), i18n.use_language(lang):
                active = {**self.state, 'phase': 'product_observing', 'product_running': True, 'running': True}
                with patch.object(access_cli, 'read_state', return_value=active), \
                     patch.object(access_cli, 'send_command', return_value=queued), \
                     redirect_stdout(io.StringIO()) as output:
                    rc = access_cli.main(['--project', str(self.project), 'stop'])
                self.assertEqual(rc, 0)
                payload = json.loads(output.getvalue())
                self.assertEqual(payload['acknowledgement'], 'broker_closed_cleanly')
                self.assertEqual(payload['phase'], 'closed')
                self.assertTrue(payload['receipt']['success'])
                self.assertTrue(payload['receipt']['cleanup_complete'])

        # If a real receipt exists alongside closed state, prefer the real receipt.
        real_receipt = {
            'id': cmd_id, 'processed_at': common.now(), 'success': True,
            'stop_requested': True, 'cleanup_complete': True, 'cleanup_pending': False,
        }
        common.atomic_json(self.session / 'receipts' / f'{cmd_id}.json', real_receipt)
        checked = access_cli.wait_receipt(self.project, queued, timeout=0.5, allow_clean_close=True)
        self.assertEqual(checked['acknowledgement'], 'processed')
        self.assertEqual(checked['receipt'], real_receipt)

    def test_stop_wait_receipt_fails_closed_when_broker_closed_with_error_or_incomplete_cleanup(self):
        cmd_id = 'd' * 32
        queued = {'queued': cmd_id, 'session_id': 'product-test', 'acknowledgement': 'queued_only'}
        for bad_name, overrides in (
            ('failed_phase', {'phase': 'failed', 'cleanup_state': 'complete', 'last_error': None}),
            ('incomplete_cleanup', {'phase': 'closed', 'cleanup_state': 'failed', 'last_error': None}),
            ('pending_cleanup', {'phase': 'closed', 'cleanup_state': 'complete', 'cleanup_pending': True, 'last_error': None}),
            ('last_error_set', {'phase': 'closed', 'cleanup_state': 'complete', 'last_error': 'cleanup_err'}),
            ('still_product_running', {'phase': 'closed', 'cleanup_state': 'complete', 'product_running': True, 'last_error': None}),
        ):
            with self.subTest(case=bad_name):
                bad_state = {
                    **self.state,
                    'running': False,
                    'product_running': False,
                    'cleanup_pending': False,
                    **overrides,
                }
                common.atomic_json(self.session / 'state.json', bad_state)
                res = access_cli.wait_receipt(self.project, queued, timeout=0.05, allow_clean_close=True)
                self.assertEqual(res['acknowledgement'], 'receipt_timeout')

    def test_check_update_cli_exit_codes_and_text_mode(self):
        from elite_access.updater import InstalledBuild, RemoteRelease, UpdateCheckResult

        installed = InstalledBuild(
            version='1.0.0-beta.2', tag='v1.0.0-beta.2', git_commit='aaa',
            built_at_utc='2026-12-17T00:00:00Z', content_sha256='1' * 64,
            zip_sha256=None, collector_sha256=None, desktop_helper_sha256=None,
            managed_entries=(), is_portable=False, is_git_checkout=True,
        )
        remote = RemoteRelease(
            tag='v1.0.0-beta.3', version='1.0.0-beta.3', name='v1.0.0-beta.3',
            body='', html_url='https://github.com/sheldon-im/elite-dangerous-access/releases/tag/v1.0.0-beta.3',
            published_at_utc='2026-12-18T00:00:00Z',
            zip_name='EliteDangerousAccess-v1.0.0-beta.3-win64-portable.zip',
            zip_url='https://github.com/sheldon-im/elite-dangerous-access/releases/download/v1.0.0-beta.3/EliteDangerousAccess-v1.0.0-beta.3-win64-portable.zip',
            zip_size=100, zip_updated_at_utc='2026-12-18T00:00:00Z',
            api_zip_sha256=None, sha256sums_url=None, manifest_url=None,
        )
        cases = (
            (UpdateCheckResult('up_to_date', installed, remote, 'same', None, False, False), 0),
            (UpdateCheckResult('update_available', installed, remote, 'newer_semver', None, False, False), 10),
            (UpdateCheckResult('hotfix_available', installed, remote, 'same_tag_newer_hash', None, False, False), 10),
            (UpdateCheckResult('error', installed, None, '', 'network down', False, False), 1),
        )
        for result, expected_rc in cases:
            with self.subTest(status=result.status), \
                 patch('elite_access.updater.check_for_update', return_value=result), \
                 redirect_stdout(io.StringIO()) as out:
                rc = access_cli.main(['--project', str(self.project), '--check-update'])
            self.assertEqual(rc, expected_rc)
            parsed = json.loads(out.getvalue())
            self.assertEqual(parsed['status'], result.status)

        with patch('elite_access.updater.check_for_update', return_value=cases[1][0]), \
             redirect_stdout(io.StringIO()) as out_txt, i18n.use_language('en'):
            rc_txt = access_cli.main(['--project', str(self.project), '--check-update', '--text'])
        self.assertEqual(rc_txt, 10)
        self.assertIn('1.0.0-beta.3', out_txt.getvalue())

        # Missing both --check-update and subcommand still exits 2.
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as done:
            access_cli.main(['--project', str(self.project)])
        self.assertEqual(done.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
