"""Independent owned bytes, full text and method paths, no collector process."""
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from native import registered_ui_probe as probe
from native.registered_ui_acquisition import required_source_paths
from native.test_registered_dialog_text import RegisteredDialogMemory


def make_unknown_root(memory):
    traits = memory.make_traits('FixtureUnsupportedApp', [
        ('_dialogBox', 3, 0x1d0), ('fixtureNative', 11, 0),
    ])
    memory.app = memory.attach(memory.root, traits)
    memory.link(memory.app, 0x1d0, memory.box)
    array, = struct.unpack_from('<Q', memory.data, traits + 0x38)
    namespace = memory.alloc(0x40)
    memory.pack(namespace, '<Q', memory.module_base + 0x04df93e0)
    memory.pack(namespace + 0x28, '<Q', 0)
    memory.pack(namespace + 0x38, '<Q', memory.string(''))
    memory.pack(array + 64 + 24, '<Q', namespace)
    table, values = memory.alloc(24), memory.alloc(32)
    memory.pack(traits + 0xb8, '<Q', table)
    memory.pack(table, '<3Q', traits, values, 1)
    memory.pack(values, '<I', 5)
    memory.pack(values + 16, '<Q', memory.module_base + 0x1234)
    return memory


class IndependentRootMetadataTests(unittest.TestCase):
    def test_unsupported_root_real_method_metadata_keeps_research_boundary(self):
        memory = make_unknown_root(RegisteredDialogMemory())
        baseline, _ = memory.capture_registered(details=True)
        self.assertTrue(baseline['complete'], baseline.get('error'))
        self.assertNotIn('root_metadata_research', baseline)
        self.assertEqual(baseline['candidates'][0]['state'], 'unsupported_root_class')
        result, requests = memory.capture_registered(root_metadata=True)
        self.assertTrue(result['complete'], result.get('error'))
        metadata = result['root_metadata_research']
        self.assertIs(metadata['native_end_verified'], True)
        self.assertIs(metadata['product_eligible'], False)
        self.assertIs(metadata['global_input_owner_verified'], False)
        self.assertEqual(metadata['nodes'][0]['class']['qualified_name'], 'FixtureUnsupportedApp')
        methods = metadata['methods']
        self.assertEqual(methods['item']['as3'], memory.app['as3'])
        self.assertEqual(methods['method_count'], 1)
        self.assertFalse(methods['method_execution_verified'])
        method, = methods['methods']
        self.assertEqual(method['binding']['name'], 'fixtureNative')
        self.assertEqual(method['descriptor_rva'], '0x1234')
        self.assertFalse(method['original_abc_body_read'])
        self.assertTrue(any(r['phase'] == 'end_recheck' and r['event'] == 'attempt' for r in requests))

    def test_late_text_real_named_leaf_preserves_owner_and_end(self):
        memory = make_unknown_root(RegisteredDialogMemory())
        result, requests = memory.capture_registered(root_metadata=True,
            root_metadata_path=['_dialogBox', 'dialogText'], root_metadata_text=True)
        self.assertTrue(result['complete'], result.get('error'))
        metadata = result['root_metadata_research']
        self.assertIsNone(metadata['methods'])
        self.assertIs(metadata['native_end_verified'], True)
        self.assertEqual(metadata['text']['text'], 'Fixture body')
        self.assertEqual(metadata['text']['owner_slot'], hex(int(memory.box['as3'], 16) + 0x1b8))
        self.assertIs(metadata['text']['text_late_observation']['dependency_rechecks_complete'], True)
        self.assertEqual([r['phase'] for r in requests if r['event'] == 'attempt' and r['kind'] == 'read'
                          and r['request'][0] == memory.body_text_bytes],
                         ['late_text_collection', 'late_text_recheck'])

    def test_actual_child_membership_or_late_text_drift_prevents_publication(self):
        for mode in ('membership', 'late_text', 'native_end'):
            with self.subTest(mode=mode):
                memory = make_unknown_root(RegisteredDialogMemory())
                if mode == 'membership':
                    # Preserve the AS3 owner and child backlink, remove the
                    # matching member from the actual parent child array.
                    memory.set_children(memory.box_d, [memory.title_wrapper, memory.list_d])
                elif mode == 'late_text':
                    memory.text_changes_at_recheck = True
                else:
                    memory.end_override['identity_and_file_verified_at_end'] = False
                result, _ = memory.capture_registered(root_metadata=True,
                    root_metadata_path=['_dialogBox', 'dialogText'], root_metadata_text=True)
                self.assertFalse(result['complete'], result)
                self.assertNotIn('root_metadata_research', result)
                self.assertNotIn('candidates', result)
                self.assertEqual(memory.ended, int(mode == 'native_end'))

    def test_nonunique_current_registry_does_not_invoke_new_path(self):
        memory = make_unknown_root(RegisteredDialogMemory())
        node, = struct.unpack_from('<Q', memory.data, memory.ui_group + 0x28)
        resource2, node2 = memory.alloc(0x488), memory.alloc(24)
        memory.data[resource2:resource2 + 0x488] = memory.data[memory.resource:memory.resource + 0x488]
        memory.pack(node, '<Q', node2)
        memory.pack(node2, '<3Q', memory.ui_group + 0x28, node, resource2)
        memory.pack(memory.ui_group + 0x30, '<Q', node2)
        memory.pack(memory.ui_group + 0x3c, '<I', 2)
        result, requests = memory.capture_registered(root_metadata=True)
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual(result['candidate_count'], 2)
        self.assertEqual(result['root_metadata_research']['state'], 'root_not_unique')
        self.assertFalse(any(r['phase'] == 'current_registered_root_metadata' for r in requests))

    def test_missing_helper_changes_standard_closure_and_rejects_diagnostic(self):
        baseline = set(required_source_paths(ROOT))
        self.assertIn('native/current_registered_root_metadata.py', baseline)
        with tempfile.TemporaryDirectory() as directory:
            isolated = Path(directory)
            for name in baseline:
                path = isolated / name
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, path)
            self.assertEqual(set(probe._root_metadata_source_closure(isolated)), baseline)
            (isolated / 'native/current_registered_root_metadata.py').unlink()
            from elite_access.menu_acquisition import AcquisitionNotReady
            self.assertNotEqual(set(required_source_paths(isolated)), baseline)
            with self.assertRaisesRegex(AcquisitionNotReady, 'source_entrypoint_missing'):
                probe._root_metadata_source_closure(isolated)


if __name__ == '__main__':
    unittest.main()
