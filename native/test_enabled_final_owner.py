"""Exercise the enabled CLI with a real canonical-state gate and a fake collector."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, Mock, patch


ROOT = Path(__file__).resolve().parents[1]
from native import registered_ui_probe as probe
from native.current_menu_probe import require_current_state


class EnabledFinalOwnerTests(unittest.TestCase):
    def setUp(self):
        forbidden = patch('subprocess.Popen', side_effect=AssertionError('process forbidden'))
        forbidden.start()
        self.addCleanup(forbidden.stop)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)
        self.runtime = self.project / 'runtime'
        self.session = self.runtime / 'sessions/fixture'
        self.session.mkdir(parents=True)
        self.state_path = self.session / 'state.json'
        self.active_path = self.runtime / 'active.json'
        self.output = self.project / 'out'
        self.state = {'session_id': 'fixture', 'session_directory': str(self.session),
            'launch_token': 'a' * 32, 'mode': 'research', 'generation': None,
            'phase': 'observing', 'accepting_commands': True, 'build_id': probe.BUILD_ID,
            'game': {'pid': 11, 'creation': 21, 'path': str(self.project / 'game.exe')},
            'runner': {'pid': 12, 'creation': 22, 'path': str(self.project / 'runner.exe')}}
        self.events = []
        self.runner_alive = Mock(return_value=True)

    def write_state(self, state):
        data = json.dumps(state).encode('utf-8')
        self.state_path.write_bytes(data)
        self.active_path.write_bytes(data)

    def run_cli(self, *, variant=None, enabled=True, join=False, already_failed=False):
        self.write_state(self.state)
        options = ['--state', str(self.state_path), '--collector', str(self.project / 'fixture.exe'),
                   '--output', str(self.output), '--focus-only', '--focus-input-scope']
        if enabled:
            options += ['--enabled-contract']
        if join:
            selector = self.project / 'selector.json'
            selector.write_text(json.dumps([probe.HOME_SELECT_INTERFACE_SELECTOR]), encoding='utf-8')
            options += ['--focus-named-original', '--focus-original-selectors', str(selector), '--input-method-link',
                        '--home-select-predicate', '--enabled-local-value', '--enabled-state-signal', '--ui-enabled-research']
        collector = MagicMock()
        collector.__enter__.return_value.digest = 'b' * 64
        result = {'complete': not already_failed, 'product_eligible': False,
                  'packet_end': {'validated': not already_failed}}
        if already_failed:
            result['error'] = {'type': 'NativeReadError', 'message': 'original_failure'}
        else:
            result['candidates'] = [{'details': {'ui_enabled_research': {'product_eligible': False}}}]

        def state_gate(project, path):
            self.assertEqual(project, ROOT)
            self.events.append('state')
            return require_current_state(self.project, path, runner_alive=self.runner_alive)

        def source_gate(project):
            self.assertEqual(project, ROOT)
            after = 'enabled_sources' in self.events
            self.events.append('enabled_sources')
            if after:
                if variant == 'source':
                    return {'source': 'changed'}
                if variant == 'stop':
                    (self.session / 'stop.json').touch()
                if isinstance(variant, dict):
                    self.write_state({**self.state, **variant})
            return {'source': 'original'}

        def native_probe(*args, **kwargs):
            self.events.append('probe')
            self.assertIs(args[0], collector.__enter__.return_value)
            return result

        with patch.object(probe, 'ROOT', ROOT), patch.object(probe, 'require_current_state', side_effect=state_gate), \
                patch.object(probe, '_enabled_contract_source_closure', side_effect=source_gate), \
                patch.object(probe, '_home_select_source_closure', return_value={'home': 'original'}), \
                patch.object(probe, 'ModuleWatchSession', return_value=collector), \
                patch.object(probe, 'probe_registered_ui', side_effect=native_probe), redirect_stdout(StringIO()):
            code = probe.main(options)
        collector.__enter__.assert_called_once()
        collector.__exit__.assert_called_once()
        return code, json.loads((self.output / 'summary.json').read_bytes())

    def assert_rejected(self, code, saved, reason):
        self.assertEqual(code, 2)
        self.assertIs(saved['complete'], False)
        self.assertEqual(saved['state'], 'invalidated')
        self.assertEqual(saved['error']['message'], reason)
        self.assertNotIn('candidates', saved)
        self.assertIs(saved['product_eligible'], False)

    def test_join_success_has_same_coordinator_receipt_after_source(self):
        code, saved = self.run_cli(join=True)
        self.assertEqual(code, 0)
        self.assertIs(saved['complete'], True)
        self.assertIs(saved['product_eligible'], False)
        self.assertEqual(self.events, ['state', 'enabled_sources', 'state', 'probe', 'state', 'enabled_sources', 'state'])
        self.assertEqual(self.runner_alive.call_count, 4)
        receipt = saved['provenance']['enabled_contract_coordinator_after_sources']
        self.assertEqual(receipt['launch_token'], self.state['launch_token'])
        self.assertEqual(receipt['runner'], self.state['runner'])
        self.assertIs(receipt['worker_identity_verified'], True)

    def test_same_sources_but_new_launch_during_hash_retires_join(self):
        code, saved = self.run_cli(variant={'launch_token': 'c' * 32}, join=True)
        self.assert_rejected(code, saved, 'registered_ui_enabled_contract_coordinator_changed')
        self.assertEqual(self.events[-2:], ['enabled_sources', 'state'])
        self.assertEqual(self.runner_alive.call_count, 4)
        self.assertIs(saved['packet_end']['validated'], True)

    def test_stop_arriving_during_hash_prevents_final_state_acceptance(self):
        code, saved = self.run_cli(variant='stop')
        self.assert_rejected(code, saved, 'coordinator_stop_requested')
        self.assertEqual(self.events[-2:], ['enabled_sources', 'state'])
        self.assertEqual(self.runner_alive.call_count, 3)

    def test_source_change_still_has_priority(self):
        code, saved = self.run_cli(variant='source')
        self.assert_rejected(code, saved, 'registered_ui_enabled_contract_source_closure_changed')
        self.assertEqual(self.events[-1], 'enabled_sources')
        self.assertEqual(self.runner_alive.call_count, 3)

    def test_mode_change_during_hash_retires_join(self):
        code, saved = self.run_cli(variant={'mode': 'product'}, join=True)
        self.assert_rejected(code, saved, 'registered_ui_enabled_contract_coordinator_changed')

    def test_product_mode_plain_enabled_remains_supported(self):
        self.state.update(mode='product', generation=1)
        code, saved = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn('enabled_contract_coordinator_after_sources', saved['provenance'])

    def test_same_process_new_product_generation_retires_plain_enabled(self):
        self.state.update(mode='product', generation=1)
        code, saved = self.run_cli(variant={'generation': 2})
        self.assert_rejected(code, saved, 'registered_ui_enabled_contract_coordinator_changed')

    def test_bool_cannot_replace_same_numeric_generation(self):
        self.state.update(mode='product', generation=1)
        code, saved = self.run_cli(variant={'generation': True})
        self.assert_rejected(code, saved, 'registered_ui_enabled_contract_coordinator_changed')

    def test_non_enabled_cli_does_not_add_gate(self):
        code, saved = self.run_cli(enabled=False)
        self.assertEqual(code, 0)
        self.assertNotIn('enabled_contract_coordinator_after_sources', saved['provenance'])
        self.assertEqual(self.events, ['state', 'state', 'probe', 'state'])

    def test_completed_false_preserves_original_error_and_does_not_add_gate(self):
        code, saved = self.run_cli(variant='stop', already_failed=True)
        self.assertEqual(code, 2)
        self.assertEqual(saved['error'], {'type': 'NativeReadError', 'message': 'original_failure'})
        self.assertEqual(self.events[-1], 'enabled_sources')
        self.assertNotIn('enabled_contract_coordinator_after_sources', saved['provenance'])

    def test_only_active_owner_changes_during_source_hash(self):
        initial_write = self.write_state
        calls = []

        def write(value):
            calls.append(1)
            if len(calls) == 1:
                initial_write(value)
            else:
                self.active_path.write_text(json.dumps({**self.state, 'launch_token': 'c' * 32}), encoding='utf8')

        with patch.object(self, 'write_state', side_effect=write):
            code, result = self.run_cli(variant={'launch_token': 'c' * 32}, join=True)
        self.assertEqual(code, 2)
        self.assertFalse(result['complete'])
        self.assertNotIn('candidates', result)
        self.assertFalse(result['product_eligible'])

    def test_runner_lost_at_final_gate_rejects(self):
        self.runner_alive.side_effect = [True, True, True, False]
        code, result = self.run_cli(join=True)
        self.assertEqual(code, 2)
        self.assertFalse(result['complete'])
        self.assertNotIn('candidates', result)
        self.assertEqual(self.runner_alive.call_count, 4)
