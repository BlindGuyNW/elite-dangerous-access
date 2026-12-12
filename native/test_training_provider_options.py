"""Research opt-in travels through existing ownership and source boundaries."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from native import current_training_list_impl as training
from native import registered_ui_probe as probe
from native import session_panel_semantics as panel
from native import test_session_panel_semantics as fixture


class ProviderOptionsTests(unittest.TestCase):
    def test_provider_requires_exact_training_flag_before_any_read(self):
        for options in ({'training_provider_selection': True},
                        {'training_provider_selection': 1, 'training_list_impl': True},
                        {'training_provider_selection': True, 'training_list_impl': 1}):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, 'options_invalid'):
                probe.probe_registered_ui(None, game={}, session_id='unused', **options)
            with self.subTest(panel_options=options), patch.object(panel, 'current_session_panel') as opened:
                with self.assertRaisesRegex(ValueError, 'options_invalid'):
                    panel.read_session_list(None, None, None, **options)
                opened.assert_not_called()

    def test_other_scopes_and_product_fence_reject_before_native_begin(self):
        for extra in ({'root_metadata': True}, {'world_activity': True}, {'dialog_text': True},
                      {'focus_only': True}, {'read_fence_sink': lambda _: None}):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, 'options_invalid'):
                probe.probe_registered_ui(None, game={}, session_id='unused', details=True,
                    focus_input_scope=True, training_list_impl=True, training_provider_selection=True, **extra)

    def test_cli_invalid_combinations_never_read_coordinator(self):
        for flags in (['--training-provider-selection'],
                      ['--training-list-impl', '--training-provider-selection', '--root-metadata'],
                      ['--training-list-impl', '--training-provider-selection', '--world-activity']):
            with self.subTest(flags=flags), patch.object(probe, 'require_current_state') as current:
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    probe.main(['--state', 'unused', '--collector', 'unused', '--output', 'unused', *flags])
                current.assert_not_called()

    def test_owned_panel_forwards_only_explicit_opt_in(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                memory = fixture.SessionPanelMemory()
                traits = memory.make_traits(panel.SESSION_ROW, [('_isFocused', 5, 0x234),
                    ('_toggled', 5, 0x235), ('_skin', 3, 0x258), ('_parentFocusElement', 3, 0x270)])
                for row in memory.rows:
                    memory.set_traits(row, traits)
                options = {'training_list_impl': True}
                if enabled:
                    options['training_provider_selection'] = True
                with patch.object(training, 'read_training_list_impl', return_value={'fixture': True}) as reader:
                    with patch.object(fixture, 'read_session_list',
                                      side_effect=lambda *args: panel.read_session_list(*args, **options)):
                        result, reads = memory.collect()
                    fixture.finish_texts(memory, reads)
                self.assertEqual(result['training_list_impl_research'], {'fixture': True})
                reader.assert_called_once()
                self.assertEqual(reader.call_args.kwargs.get('_provider_selection', False), enabled)
                self.assertEqual('_provider_selection' in reader.call_args.kwargs, enabled)
                self.assertEqual(len(reader.call_args.kwargs['_visible_rows'][0]), 2)

    def test_cli_product_or_late_sources_and_coordinator_cannot_publish(self):
        for mode in ('valid', 'product', 'sources', 'coordinator'):
            with self.subTest(mode=mode), TemporaryDirectory() as directory:
                output = Path(directory) / 'capture'
                state = {'session_id': 'fixture', 'mode': 'product' if mode == 'product' else 'research',
                         'game': {'pid': 1, 'creation': 2, 'path': 'fixture.exe'}}
                states = [(state, None, {})] * 3
                states.append(({**state, 'mode': 'product'} if mode == 'coordinator' else state, None, {}))
                context = MagicMock()
                context.__enter__.return_value.digest = 'fixture'
                closures = [{'source': 'first'}, {'source': 'second' if mode == 'sources' else 'first'}]
                with (patch.object(probe, 'require_current_state', side_effect=states),
                      patch.object(probe, 'state_key', return_value='fixture-owner'),
                      patch.object(probe, 'ModuleWatchSession', return_value=context) as opened,
                      patch.object(probe, '_training_list_impl_source_closure', side_effect=closures),
                      patch.object(probe, 'probe_registered_ui', return_value={
                          'complete': True, 'candidates': [{'fixture': True}]}) as collected,
                      redirect_stdout(StringIO()), redirect_stderr(StringIO())):
                    args = ['--state', 'unused', '--collector', 'fixture.exe', '--output', str(output),
                            '--training-list-impl', '--training-provider-selection']
                    if mode == 'product':
                        with self.assertRaises(SystemExit):
                            probe.main(args)
                        opened.assert_not_called()
                        continue
                    self.assertEqual(probe.main(args), 0 if mode == 'valid' else 2)
                self.assertIs(collected.call_args.kwargs['training_provider_selection'], True)
                self.assertIs(collected.call_args.kwargs['training_list_impl'], True)
                self.assertIs(collected.call_args.kwargs['focus_input_scope'], True)
                saved = json.loads((output / 'summary.json').read_bytes())
                self.assertEqual(saved['complete'], mode == 'valid')
                if mode != 'valid':
                    self.assertNotIn('candidates', saved)


if __name__ == '__main__':
    unittest.main()
