from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from elite_access import access_cli, cli, runtime_manager


class CliTests(unittest.TestCase):
    def test_public_help_is_utf8_and_does_not_expose_private_worker(self):
        script = Path(__file__).resolve().parents[1] / 'research.py'
        if not script.is_file():
            self.skipTest('research.py omitted in public runtime export')
        result = subprocess.run([sys.executable, str(script), '--help'], capture_output=True,
                                env={**os.environ, 'PYTHONIOENCODING': 'cp949'}, timeout=10,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(result.returncode, 0)
        help_text = result.stdout.decode('utf-8')
        self.assertIn('접근성 연구 실행기', help_text)
        self.assertNotIn('_worker', help_text)
        self.assertNotIn('SUPPRESS', help_text)
        for command in ('recover', 'capture', 'progress', 'replay', 'audit-menu'):
            self.assertIn(command, help_text)

    def test_private_worker_route_only_passes_the_named_config(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            config = {'project': directory, 'session_id': 'fixture'}
            path.write_text(json.dumps(config), encoding='utf-8')
            with patch.object(cli, 'run_worker') as worker:
                self.assertEqual(cli.main(['_worker', str(path)]), 0)
                worker.assert_called_once_with(config)

    def test_recover_command_uses_the_explicit_project(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(cli, 'recover', return_value={'status': 'idle'}) as recovery:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(['--project', directory, 'recover']), 0)
            recovery.assert_called_once_with(Path(directory).resolve())

    def test_product_text_status_distinguishes_ready_waiting_and_nvda_failure(self):
        from elite_access.i18n import use_language
        data = {'phase': 'product_observing', 'running': True, 'nvda': 'available',
                'text': '접근성 실행기가 연결되어 있습니다.'}
        cases = (
            ({'menus': {'current_focus_available': True}}, '현재 메뉴 항목을 읽을 수 있습니다.'),
            ({'menus': {'reason': 'home_no_named_focus'}}, '현재 메뉴 항목을 확인할 수 없습니다.'),
            ({'menus': {'reason': 'registered_target_root_absent'}}, '현재 읽을 수 있는 메뉴를 찾지 못했습니다.'),
            ({'nvda': 'delivery_failed', 'menus': {'current_focus_available': True}}, 'NVDA 음성 전달 중 오류'),
            ({'running': None, 'text': '최신 상태를 확인하지 못했습니다.',
              'menus': {'current_focus_available': True}}, '최신 상태를 확인하지 못했습니다.'),
        )
        with use_language('ko'):
            for fields, expected in cases:
                with self.subTest(fields=fields), patch.object(access_cli, 'product_status', return_value={**data, **fields}), \
                        redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(access_cli.main(['status', '--text']), 0)
                    self.assertIn(expected, output.getvalue())
                    self.assertNotIn('{', output.getvalue())
                    if fields.get('running', True) is None or 'nvda' in fields:
                        self.assertNotIn('현재 메뉴 항목을 읽을 수 있습니다.', output.getvalue())
        with use_language('en'):
            with patch.object(access_cli, 'product_status', return_value={**data, 'text': 'Accessibility runner is connected.', 'menus': {'current_focus_available': True}}), \
                    redirect_stdout(io.StringIO()) as output:
                self.assertEqual(access_cli.main(['status', '--text']), 0)
                self.assertIn('Current menu items are readable.', output.getvalue())

    def test_replay_routes_explicit_final_state_to_file_only_host(self):
        with patch.object(cli, 'replay_accessibility', return_value={'complete': True}) as replay, redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['replay','record.jsonl','--strict','--state','state.json']),0)
        replay.assert_called_once_with(Path('record.jsonl'), strict=True, state_path=Path('state.json'),
                                       require_official_receipts=False)

    def test_explicit_receipt_gate_returns_failure_for_missing_receipts(self):
        output = {'complete': True, 'accessibility': {'official_receipts': {'unverified': 1}, 'diagnostics': []}}
        with patch.object(cli, 'replay_accessibility', return_value=output) as replay, redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['replay', 'record.jsonl', '--require-official-receipts']), 2)
        replay.assert_called_once_with(Path('record.jsonl'), strict=False, state_path=None,
                                       require_official_receipts=True)

    def test_menu_audit_requires_completed_and_no_unexplained_attempts(self):
        command = ['audit-menu', 'session', 'reader']
        output = {'status': 'audited', 'counts': {'completed': 1}, 'diagnostics': [],
                  'attempts': [{'status': 'completed'}, {'status': 'cancelled'}]}
        with patch('elite_access.menu_archive_replay.audit_menu_archive', return_value=output) as audit, \
                redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(command), 0)
            output['attempts'].append({'status': 'partial'})
            self.assertEqual(cli.main(command), 2)
        audit.assert_called_with(Path('session'), Path('reader'))

    def test_research_key_modifiers_are_not_lost(self):
        with patch.object(cli, 'send_command', return_value={}) as send, redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['action', '--key', 'Key_A', '--modifier', 'Key_LeftControl',
                                       '--evidence', 'active text input']), 0)
        self.assertEqual(send.call_args.args[1]['modifiers'], ['Key_LeftControl'])

    def test_observation_carries_independent_response_reference(self):
        with patch.object(cli, 'send_command', return_value={}) as send, redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['observe', 'training', '--evidence', 'directly observed change',
                                       '--stage', 'gameplay', '--response-to', 'a' * 32]), 0)
        self.assertEqual(send.call_args.args[1]['response_to'], 'a' * 32)
        self.assertEqual(send.call_args.args[1]['stage'], 'gameplay')

    def test_cycle_report_does_not_record_without_explicit_flag(self):
        with tempfile.TemporaryDirectory() as directory:
            stages = Path(directory) / 'stages.json'
            stages.write_text('{}', encoding='utf-8')
            with patch('elite_access.scenario.report_session', return_value={'valid': False}) as report, \
                 patch('elite_access.scenario.finalize_cycle', create=True) as finalize, redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(['--project', directory, 'validate-cycle', 'trace.jsonl',
                                           '--state', 'state.json', '--stages', str(stages)]), 2)
            report.assert_called_once()
            self.assertFalse(report.call_args.kwargs['coordinator_attested'])
            self.assertEqual(report.call_args.kwargs['project_root'], Path(directory).resolve())
            finalize.assert_not_called()

    def test_receipt_wait_checks_identity_and_does_not_claim_game_response(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = {'queued': 'a' * 32, 'session_id': 'trial', 'game_response_verified': False}
            path = root / 'runtime/sessions/trial/receipts' / ('a' * 32 + '.json')
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({'id': 'a' * 32, 'success': True}), encoding='utf-8')
            checked = cli.wait_receipt(root, result)
            self.assertEqual(checked['acknowledgement'], 'processed')
            self.assertFalse(checked['game_response_verified'])
            path.write_text(json.dumps({'id': 'b' * 32, 'success': True}), encoding='utf-8')
            with self.assertRaises(ValueError):
                cli.wait_receipt(root, result)

    def test_receipt_timeout_does_not_retry_or_change_the_request(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(cli, 'send_command') as send:
            result = {'queued': 'a' * 32, 'session_id': 'trial', 'game_response_verified': False}
            checked = cli.wait_receipt(Path(directory), result, timeout=0)
            self.assertEqual(checked['acknowledgement'], 'receipt_timeout')
            self.assertFalse(checked['input_retried'])
            self.assertFalse(checked['game_response_verified'])
            send.assert_not_called()


class ReceiptReadRetryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.result = {'queued': 'a' * 32, 'session_id': 'trial', 'game_response_verified': False}
        self.receipt = {'id': 'a' * 32, 'success': True, 'processed_at': '2020-01-01T00:00:00+00:00'}
        self.path = self.root / 'runtime/sessions/trial/receipts' / ('a' * 32 + '.json')
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps(self.receipt), encoding='utf-8')

    @staticmethod
    def denied(code=None):
        error = PermissionError(13, 'temporary receipt read collision', 'fixture-receipt.json')
        if code is not None:
            error.winerror = code
        return error

    def test_sharing_retry_preserves_receipt_timestamp_success_and_failure(self):
        original_request = self.result.copy()
        before = self.path.read_bytes(), self.path.stat().st_mtime_ns
        for success in (True, False):
            receipt = {**self.receipt, 'success': success}
            with self.subTest(success=success), patch.object(Path, 'read_text',
                    side_effect=[self.denied(32), json.dumps(receipt)]) as read, \
                    patch.object(runtime_manager.time, 'sleep') as sleep, \
                    patch.object(cli, 'send_command') as send:
                checked = cli.wait_receipt(self.root, self.result)
            self.assertEqual(read.call_count, 2)
            sleep.assert_called_once_with(.01)
            send.assert_not_called()
            self.assertEqual(checked['receipt'], receipt)
            self.assertEqual(checked['acknowledgement'], 'processed')
            self.assertFalse(checked['game_response_verified'])
            self.assertEqual(self.result, original_request)
        self.assertEqual((self.path.read_bytes(), self.path.stat().st_mtime_ns), before)

    def test_retry_expiration_preserves_original_error_and_never_resends(self):
        first, later = self.denied(32), self.denied(5)
        clock, waits = [0.0], []
        def advance(delay):
            waits.append(delay)
            clock[0] += delay
        with patch.object(Path, 'read_text', side_effect=[first, later, later]) as read, \
                patch.object(runtime_manager, 'STATE_READ_TIMEOUT', .025), \
                patch.object(runtime_manager.time, 'monotonic', side_effect=lambda: clock[0]), \
                patch.object(runtime_manager.time, 'sleep', side_effect=advance), \
                patch.object(cli, 'send_command') as send:
            with self.assertRaises(PermissionError) as caught:
                cli.wait_receipt(self.root, self.result)
        self.assertIs(caught.exception, first)
        self.assertEqual(read.call_count, 3)
        self.assertAlmostEqual(sum(waits), .025)
        send.assert_not_called()
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')), self.receipt)

    def test_disappearance_after_denial_is_not_reported_as_receipt_timeout(self):
        first = self.denied()
        with patch.object(Path, 'read_text', side_effect=[first, FileNotFoundError('disappeared')]), \
                patch.object(runtime_manager.time, 'sleep'), patch.object(cli, 'send_command') as send:
            with self.assertRaises(PermissionError) as caught:
                cli.wait_receipt(self.root, self.result, timeout=0)
        self.assertIs(caught.exception, first)
        send.assert_not_called()

    def test_receipt_identity_validation_still_runs_after_sharing_retry(self):
        for receipt in ({**self.receipt, 'id': 'b' * 32}, {**self.receipt, 'success': 'yes'}):
            with self.subTest(receipt=receipt), patch.object(Path, 'read_text',
                    side_effect=[self.denied(), json.dumps(receipt)]), \
                    patch.object(runtime_manager.time, 'sleep'), patch.object(cli, 'send_command') as send:
                with self.assertRaisesRegex(ValueError, '영수증이 요청과 일치'):
                    cli.wait_receipt(self.root, self.result)
            send.assert_not_called()

    def test_product_cli_transient_read_failure_does_not_resubmit_stop(self):
        state = {'mode': 'product', 'phase': 'product_observing', 'running': True}
        for success in (True, False):
            receipt = {**self.receipt, 'success': success}
            with self.subTest(success=success), patch.object(access_cli, 'read_state', return_value=state), \
                    patch.object(access_cli, 'send_command', return_value=self.result) as send, \
                    patch.object(Path, 'read_text', side_effect=[self.denied(), json.dumps(receipt)]), \
                    patch.object(runtime_manager.time, 'sleep'), redirect_stdout(io.StringIO()) as output:
                code = access_cli.main(['--project', str(self.root), 'stop'])
            self.assertEqual(code, 0 if success else 1)
            send.assert_called_once_with(self.root.resolve(), {'kind': 'stop'}, mode='product')
            observed = json.loads(output.getvalue())
            self.assertEqual(observed['receipt'], receipt)
            self.assertFalse(observed['game_response_verified'])

    def test_product_cli_persistent_read_failure_is_nonzero_without_resubmit(self):
        first = self.denied()
        state = {'mode': 'product', 'phase': 'product_observing', 'running': True}
        with patch.object(access_cli, 'read_state', return_value=state), \
                patch.object(access_cli, 'send_command', return_value=self.result) as send, \
                patch.object(Path, 'read_text', side_effect=first) as read, \
                patch.object(runtime_manager, 'STATE_READ_MAX_ATTEMPTS', 2), \
                patch.object(runtime_manager.time, 'sleep'), \
                redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
            code = access_cli.main(['--project', str(self.root), 'stop'])
        self.assertEqual(code, 1)
        self.assertEqual(read.call_count, 2)
        self.assertEqual(output.getvalue(), '')
        self.assertEqual(json.loads(errors.getvalue())['error'], str(first))
        send.assert_called_once_with(self.root.resolve(), {'kind': 'stop'}, mode='product')


if __name__ == '__main__':
    unittest.main()
