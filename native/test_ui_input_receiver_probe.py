"""Invented-memory input route boundaries. No real process or input is used."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import subprocess
import unittest
from unittest.mock import patch

from native.test_abc_original_body import ABCMemory
from native.test_dialog_menu_probe import DialogMemory
from native.ui_input_receiver_probe import (BUILD_ID, read_root_input_methods,
                                            probe_input_receiver, main, capture_dispatch_slots,
                                            verify_dispatch_pair, DISPATCH_SLOT_RVA, IMAGE_SIZE)


class RootMethodsMemory(ABCMemory):
    def __init__(self):
        super().__init__()
        for row, text in ((0, 'OnInputButton'), (1, 'ReceivingButtons'),
                          (3, 'OnInputButton'), (4, 'ReceivingButtons')):
            self.pack(self.rows + 64 * row, '<Q', self.text(text))

    def inspect_input(self, **options):
        return read_root_input_methods(self.read, build_id=BUILD_ID, module_base=self.base,
            as3=self.s, owner_slot=self.slot, expected_display=self.d,
            expected_class='components::DialogButton', **options)


class RootInputMethodsTests(unittest.TestCase):
    def test_current_names_original_bodies_without_method_execution(self):
        result = RootMethodsMemory().inspect_input()
        self.assertEqual([result['methods'][n]['state'] for n in ('OnInputButton', 'ReceivingButtons')],
                         ['original_abc_body', 'original_abc_body'])
        self.assertTrue(all(m['method']['runtime_wordcode']['unmaterialized'] for m in result['methods'].values()))
        self.assertFalse(result['input_delivery_verified'])
        self.assertFalse(result['product_eligible'])

    def test_absence_and_nonmethod_storage_are_explicit_not_replacements(self):
        memory = RootMethodsMemory()
        for index in (0, 3):
            memory.pack(memory.rows + 64 * index, '<Q', memory.text('SimilarOnInputButton'))
        result = memory.inspect_input()
        self.assertEqual(result['methods']['OnInputButton']['state'], 'absent_in_complete_current_catalog')
        memory = RootMethodsMemory()
        memory.pack(memory.rows + 16, '<I', 5 << 6)
        result = memory.inspect_input()
        self.assertEqual(result['methods']['OnInputButton']['state'], 'unsupported_property_storage')

    def test_inherited_method_keeps_current_declaring_traits_and_file(self):
        memory = RootMethodsMemory()
        old_parent = struct.unpack_from('<Q', memory.data, memory.t + 0x30)[0]
        inherited = struct.unpack_from('<Q', memory.data, old_parent + 16)[0]
        declaration = memory.alloc(0xf0)
        memory.pack(declaration, '<Q', memory.base + 0x04dfc0b0)
        memory.pack(declaration + 0x28, '<4Q', 0, 0, inherited, 2)
        memory.pack(declaration + 0xe8, '<Q', memory.c)
        memory.pack(memory.t + 0x30, '<Q', declaration + 0x28)
        memory.make_row(inherited + 64, 'ReceivingButtons', 11, 2, memory.public, memory.file)
        for row in (1, 4):
            memory.pack(memory.rows + row * 64, '<Q', memory.text('Ignored'))
        memory.pack(memory.values + 64, '<I', 6)
        memory.pack(memory.values + 64 + 16, '<IIQ', 6, 0xffffffff, declaration)
        result = memory.inspect_input()['methods']['ReceivingButtons']
        self.assertEqual(result['declaring_traits'], hex(declaration))
        self.assertEqual(result['method']['method_id'], 6)

    def test_alias_value_declaring_owner_and_file_contradictions_rejected(self):
        for change in ('alias_index', 'alias_file', 'namespace_duplicate', 'value_kind', 'declaring_traits', 'file'):
            memory = RootMethodsMemory()
            if change == 'alias_index':
                memory.pack(memory.rows + 3 * 64 + 20, '<i', 2)
            elif change == 'alias_file':
                memory.pack(memory.rows + 3 * 64 + 40, '<Q', memory.file + 16)
            elif change == 'namespace_duplicate':
                memory.pack(memory.rows + 3 * 64 + 24, '<Q', memory.public)
            elif change == 'value_kind':
                memory.pack(memory.values + 96, '<I', 7)
            elif change == 'declaring_traits':
                memory.pack(memory.values + 96 + 24, '<Q', memory.t + 16)
            else:
                memory.pack(memory.ct + 0x100, '<Q', memory.file + 16)
            with self.subTest(change=change), self.assertRaises(ValueError):
                memory.inspect_input()

    def test_native_descriptor_does_not_become_original_abc_or_behavior(self):
        memory = RootMethodsMemory()
        for index in (0, 3):
            memory.pack(memory.rows + 64 * index + 40, '<Q', 0)
        memory.pack(memory.values + 96, '<I', 5)
        memory.pack(memory.values + 96 + 16, '<Q', memory.base + 0x4e0e440)
        result = memory.inspect_input()['methods']['OnInputButton']
        self.assertEqual(result['state'], 'native_method_descriptor')
        self.assertNotIn('method', result)

    def test_owner_type_class_change_and_resource_limits_rejected(self):
        for change in ('owner', 'type', 'class'):
            memory = RootMethodsMemory()
            if change == 'owner':
                memory.pack(memory.slot, '<Q', memory.s + 16)
            elif change == 'type':
                memory.pack(memory.t, '<Q', 0)
            else:
                memory.pack(memory.t + 0xe0, '<Q', memory.text('OtherRoot'))
            with self.subTest(change=change), self.assertRaises(ValueError):
                memory.inspect_input()
        with self.assertRaisesRegex(ValueError, 'read_limit'):
            RootMethodsMemory().inspect_input(max_reads=1)

    def test_late_callback_cannot_finish_with_accepted_bytes(self):
        memory = RootMethodsMemory()
        tick = [0.0]
        def late(*args):
            raw = memory.read(*args)
            tick[0] = 4.0
            return raw
        with patch('native.ui_input_receiver_probe.time.monotonic', side_effect=lambda: tick[0]), \
                self.assertRaisesRegex(ValueError, 'time_limit'):
            read_root_input_methods(late, build_id=BUILD_ID, module_base=memory.base,
                as3=memory.s, owner_slot=memory.slot, expected_display=memory.d,
                expected_class='components::DialogButton')


class InputReceiverPacketTests(unittest.TestCase):
    def fixture(self):
        memory = DialogMemory()
        old = struct.unpack_from('<Q', memory.data, memory.owner + 0xb0)[0]
        memory.resource = memory.alloc(0x800)
        memory.data[memory.resource:memory.resource + 0x3b0] = memory.data[old:old + 0x3b0]
        memory.pack(memory.owner + 0xb0, '<Q', memory.resource)
        handle = struct.unpack_from('<Q', memory.data, memory.owner + 0x108)[0]
        memory.pack(handle + 8, '<Q', memory.resource)
        memory.pack(memory.resource + 0x110, '<Q', memory.resource)
        memory.pack(memory.resource + 0x648, '<2H', 17, 18)
        memory.pack(memory.resource + 0x788, '<I', 2)
        return memory

    def capture(self, memory, callbacks=False):
        with patch('native.ui_input_receiver_probe.read_ui_button_ownership', return_value={'verified_fixture': True}), \
                patch('native.ui_input_receiver_probe.read_root_input_methods', return_value={'methods': {}, 'input_delivery_verified': False}), \
                patch('native.ui_input_receiver_probe.read_input_callback_registry', return_value={'opaque_values_fixture': True}):
            return probe_input_receiver(memory, owner=memory.owner, owner_kind='resync',
                                        game=memory.game, session_id='synthetic', callbacks=callbacks)

    def test_complete_owner_chain_and_context_do_not_claim_dispatch(self):
        result = self.capture(self.fixture())
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual(result['invoke_context']['on_input_button_handle'], 17)
        self.assertFalse(result['invoke_context']['registry_name_currently_verified'])
        self.assertFalse(result['input_delivery_verified'])
        self.assertFalse(result['product_eligible'])

    def test_owner_context_and_end_failure_discard_current_results(self):
        for change in ('context', 'owner', 'end'):
            memory = self.fixture()
            if change == 'context':
                memory.pack(memory.resource + 0x110, '<Q', memory.resource + 8)
            elif change == 'owner':
                memory.pack(memory.owner, '<Q', 0)
            else:
                memory.end_failure = True
            result = self.capture(memory)
            self.assertFalse(result['complete'])
            self.assertNotIn('root_methods', result)
            self.assertNotIn('invoke_context', result)

    def test_optional_callback_values_require_same_packet_end(self):
        memory = self.fixture()
        result = self.capture(memory, callbacks=True)
        self.assertTrue(result['complete'], result.get('error'))
        self.assertTrue(result['callback_registry']['opaque_values_fixture'])
        memory.end_failure = True
        result = self.capture(memory, callbacks=True)
        self.assertFalse(result['complete'])
        self.assertNotIn('callback_registry', result)

    def test_bound_target_stays_provisional_until_native_end(self):
        for metadata, fail_end in ((False, False), (False, True), (True, False), (True, True)):
            memory = self.fixture()
            memory.end_failure = fail_end
            registry = {'methods': {'OnInputButton': {'callbacks': [{}]}}}
            with patch('native.ui_input_receiver_probe.read_ui_button_ownership', return_value={}), \
                    patch('native.ui_input_receiver_probe.read_root_input_methods', return_value={}), \
                    patch('native.ui_input_receiver_probe.read_input_callback_registry', return_value=registry), \
                    patch('native.ui_input_receiver_probe.read_bound_callback_target',
                          return_value={'registered_receiver_metadata_verified': True, 'product_eligible': False}) as target_read:
                result = probe_input_receiver(memory, owner=memory.owner, owner_kind='resync',
                    game=memory.game, session_id='synthetic', callback_targets=not metadata,
                    callback_metadata=metadata)
            self.assertEqual(target_read.call_args.kwargs['include_original_abc'], not metadata)
            self.assertEqual(target_read.call_args.kwargs['read_field_values'], metadata)
            self.assertEqual(result['complete'], not fail_end)
            if fail_end:
                self.assertNotIn('callback_registry', result)
            else:
                target = result['callback_registry']['methods']['OnInputButton']['callbacks'][0]['target']
                self.assertTrue(target['registered_receiver_metadata_verified'])
                self.assertFalse(result['input_delivery_verified'])

    def test_listener_observations_require_typed_target_and_packet_end(self):
        for fail_end in (False, True):
            memory = self.fixture()
            memory.end_failure = fail_end
            registry = {'methods': {'OnInputButton': {'callbacks': [{}]}}}
            with patch('native.ui_input_receiver_probe.read_ui_button_ownership', return_value={}), \
                    patch('native.ui_input_receiver_probe.read_root_input_methods', return_value={}), \
                    patch('native.ui_input_receiver_probe.read_input_callback_registry', return_value=registry), \
                    patch('native.ui_input_receiver_probe.read_bound_callback_target',
                          return_value={'registered_receiver_metadata_verified': True}) as target, \
                    patch('native.ui_input_receiver_probe.read_event_listener_storage',
                          return_value={'actual_event_delivery_verified': False}) as listeners:
                result = probe_input_receiver(memory, owner=memory.owner, owner_kind='resync',
                    game=memory.game, session_id='synthetic', event_listeners=True)
            self.assertFalse(target.call_args.kwargs['include_original_abc'])
            self.assertTrue(target.call_args.kwargs['read_field_values'])
            self.assertTrue(listeners.called)
            self.assertEqual(result['complete'], not fail_end)
            if fail_end:
                self.assertNotIn('callback_registry', result)
            else:
                current = result['callback_registry']['methods']['OnInputButton']['callbacks'][0]['target']
                self.assertFalse(current['event_dispatcher_listeners']['actual_event_delivery_verified'])

    def test_late_coordinator_change_discards_nested_results(self):
        memory = self.fixture()
        memory.digest = 'fixture'
        state = dict(game=memory.game, runner=memory.game, session_id='synthetic',
                     launch_token='one', build_id=BUILD_ID)
        with tempfile.TemporaryDirectory() as directory, \
                patch('native.ui_input_receiver_probe.require_current_state', side_effect=[
                    (state, None, {}), (state, None, {}), ({**state, 'launch_token': 'two'}, None, {})]), \
                patch('native.ui_input_receiver_probe.BatchWatchSession') as factory, \
                patch('native.ui_input_receiver_probe.read_ui_button_ownership', return_value={}), \
                patch('native.ui_input_receiver_probe.read_root_input_methods', return_value={}), \
                patch('native.ui_input_receiver_probe.read_input_callback_registry', return_value={'opaque_values_fixture': True}), \
                patch('builtins.print'):
            factory.return_value.__enter__.return_value = memory
            output = Path(directory) / 'result'
            code = main(['--state', 'synthetic', '--owner', hex(memory.owner), '--owner-kind', 'resync',
                         '--collector', 'fixture', '--output', str(output), '--callbacks'])
            result = json.loads((output / 'summary.json').read_text())
        self.assertEqual(code, 2)
        self.assertFalse(result['complete'])
        self.assertNotIn('root_methods', result)
        self.assertNotIn('invoke_context', result)
        self.assertNotIn('callback_registry', result)


class DispatchSlotTests(unittest.TestCase):
    def fixture(self):
        game = {'pid': 99, 'creation': 123, 'path': 'synthetic.exe'}
        base = 0x140000000
        identity = {'pid': 99, 'creation_filetime': '123', 'image_sha256': BUILD_ID,
            'module_base': hex(base), 'module_size': IMAGE_SIZE,
            'identity_scope': 'disk_file_and_remote_pe_headers'}
        raw = struct.pack('<QiiQii', base + 0x460000, 0, 0, base + 0x461000, -8, 0)
        sample = {'pid': 99, 'creation_filetime': '123', 'build_id': BUILD_ID,
            'address': hex(base + DISPATCH_SLOT_RVA), 'rva': hex(DISPATCH_SLOT_RVA),
            'size': 32, 'bytes_hex': raw.hex(), 'double_read_equal': True, 'owner_anchor_checked': False}
        return game, base, identity, sample

    def capture(self, identity, sample):
        game = self.fixture()[0]
        lines = [{'schema': 1, 'source': 'native', 'kind': kind, 'payload': value}
                 for kind, value in (('native_identity', identity), ('native_sample', sample))]
        raw = ('\n'.join(json.dumps(row) for row in lines) + '\n').encode()
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'synthetic.exe'
            binary.write_bytes(b'synthetic-not-executed')
            with patch('native.ui_input_receiver_probe.subprocess.run',
                       return_value=subprocess.CompletedProcess([], 0, raw, b'')) as run:
                result = capture_dispatch_slots(binary, game, Path(directory) / 'module.jsonl')
            command = run.call_args.args[0]
            self.assertIn('--rva', command)
            self.assertNotIn('--serve', command)
            self.assertEqual(run.call_args.kwargs['timeout'], 10)
            return result

    def test_separate_current_module_identity_and_signed_adjustment(self):
        _, base, identity, sample = self.fixture()
        result = self.capture(identity, sample)
        self.assertEqual(result['slots']['dispatchEvent']['this_adjust'], -8)
        self.assertFalse(result['atomic_with_heap_packet'])
        pair = verify_dispatch_pair(result, result, module_base=base, collector_sha256=result['collector_sha256'])
        self.assertTrue(pair['same_bytes_around_heap_packet'])
        self.assertFalse(pair['product_eligible'])

    def test_wrong_identity_unstable_sample_target_or_after_bytes_are_rejected(self):
        for change in ('creation', 'build', 'rva', 'double', 'heap_owner', 'target'):
            _, _, identity, sample = self.fixture()
            if change == 'creation': identity['creation_filetime'] = '999'
            elif change == 'build': identity['image_sha256'] = '0' * 64
            elif change == 'rva': sample['rva'] = '0x1000'
            elif change == 'double': sample['double_read_equal'] = False
            elif change == 'heap_owner': sample['owner_anchor_checked'] = True
            else: sample['bytes_hex'] = '00' * 32
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.capture(identity, sample)
        _, base, identity, sample = self.fixture()
        before = self.capture(identity, sample)
        after = {**before, 'sample': {**sample, 'bytes_hex': '00' * 32}}
        with self.assertRaisesRegex(ValueError, 'changed_around_packet'):
            verify_dispatch_pair(before, after, module_base=base, collector_sha256=before['collector_sha256'])


if __name__ == '__main__':
    unittest.main()
