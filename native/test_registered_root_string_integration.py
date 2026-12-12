"""Stored-string integration boundaries with existing fake native session."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch


from native import registered_ui_probe as probe
from native.test_registered_root_string import StoredStringMemory


class IndependentStoredStringTests(unittest.TestCase):
    def test_maximum_raw_bytes_split_utf8_across_chunks_and_recheck_every_chunk(self):
        value = 'x' * 4095 + '한' + 'y' * (131072 - 4098)
        memory = StoredStringMemory(value)
        result, requests = memory.collect()
        self.assertTrue(result['complete'], result.get('error'))
        text = result['root_metadata_research']['stored_string']
        self.assertEqual(text['byte_count'], 131072)
        self.assertEqual(text['value'], value)
        self.assertFalse(text['displayed_text_verified'])
        self.assertFalse(text['product_eligible'])
        chunks = [r for r in requests if r['kind'] == 'read' and r['event'] == 'attempt'
                  and r['request'][2:] == [memory.string_node, memory.string_bytes, 131072]]
        expected = [(memory.string_bytes + i * 4096, 4096) for i in range(32)]
        for phase in ('current_registered_root_metadata', 'end_recheck'):
            self.assertEqual([tuple(r['request'][:2]) for r in chunks if r['phase'] == phase], expected)

    def test_cli_preserves_stored_only_result_or_discards_it_after_source_and_owner_gate(self):
        memory = StoredStringMemory()
        completed, _ = memory.collect()
        self.assertTrue(completed['complete'])
        for mode in ('success', 'source', 'owner', 'product'):
            with self.subTest(mode=mode), TemporaryDirectory() as directory:
                out = Path(directory) / 'capture'
                state = {'session_id': 'fixture', 'mode': 'product' if mode == 'product' else 'research',
                         'game': memory.game}
                # The mocked owner key is orthogonal to mode. The last check
                # alone can expose the post-source mode change.
                post = {**state, 'mode': 'product'} if mode == 'owner' else state
                context = MagicMock()
                context.__enter__.return_value.digest = 'fixture'
                with (
                    patch.object(probe, 'require_current_state',
                                 side_effect=[(state, None, {})] * 3 + [(post, None, {})]),
                    patch.object(probe, 'state_key', return_value='same-owner'),
                    patch.object(probe, '_root_metadata_source_closure',
                                 side_effect=[{'source': 'one'}, {'source': 'two' if mode == 'source' else 'one'}]),
                    patch.object(probe, 'ModuleWatchSession', return_value=context) as opened,
                    patch.object(probe, 'probe_registered_ui', return_value=dict(completed)) as collect,
                    redirect_stdout(StringIO()),
                    redirect_stderr(StringIO()),
                ):
                    args = ['--state', 'fixture.json', '--collector', 'fixture.exe', '--output', str(out),
                            '--root-metadata', '--root-metadata-string-field', 'creditsString']
                    if mode == 'product':
                        with self.assertRaises(SystemExit):
                            probe.main(args)
                        opened.assert_not_called()
                        self.assertFalse(out.exists())
                        continue
                    self.assertEqual(probe.main(args), 0 if mode == 'success' else 2)
                self.assertEqual(collect.call_args.kwargs['root_metadata_string_field'], 'creditsString')
                saved = json.loads((out / 'summary.json').read_bytes())
                self.assertEqual(saved['complete'], mode == 'success')
                if mode == 'success':
                    self.assertFalse(saved['root_metadata_research']['stored_string']['displayed_text_verified'])
                else:
                    self.assertNotIn('root_metadata_research', saved)
                    self.assertNotIn('candidates', saved)
                    self.assertIn('source_closure_changed' if mode == 'source' else 'coordinator_changed',
                                  saved['error']['message'])


if __name__ == '__main__':
    unittest.main()
