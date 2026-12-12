"""Diagnostic boundary tests; synthetic metadata, no game or VM calls."""
from copy import deepcopy
import unittest
from unittest.mock import Mock, patch
from native import dropdown_original_abc as module


def metadata():
    return {'build_id': module.BUILD_ID, 'kind': 'current_display_object_method_metadata',
        'source': 'native_research', 'class': {'qualified_name': 'frontend.skins::OptionComboBoxSkin'},
        'full_slot_ancestry_verified': True, 'display_bridge_roundtrip_verified': True,
        'methods': [{'qname': {'name': name, 'namespace_kind_low4': 1,
                            'namespace_uri': module.NAMESPACE, 'namespace_address': '0x1000'},
            'state': 'current_abc_method_id_metadata', 'declaring_relationship_verified': True,
            'binding': {'storage_kind': 11}, 'method_id': 400 + index, 'metadata_index': 80 + index,
            'declaration': {'class': {'qualified_name': module.DECLARING_CLASS},
                            'abc_file': '0x2000', 'abc_file_owner_slot': '0x3000'}}
                    for index, name in enumerate(module.NAMES)]}


class DropdownOriginalABCTests(unittest.TestCase):
    def read(self, data, **options):
        return module.read_dropdown_original_abc(Mock(), build_id=module.BUILD_ID,
                                                module_base=0x140000000, metadata=data, **options)

    def test_actual_ids_and_owner_slots_are_taken_from_each_current_method(self):
        data = metadata()
        view = Mock()
        view.method.return_value = {'code_hex': '47'}
        view.evidence.return_value = {'caller_packet_end_required': True}
        with patch.object(module, 'OriginalABC', return_value=view) as factory, \
             patch.object(module, 'read_input_instruction_symbols', return_value={'instructions': []}):
            result = self.read(data)
        factory.assert_called_once()
        self.assertEqual(factory.call_args.kwargs['abc_file'], 0x2000)
        self.assertEqual(factory.call_args.kwargs['file_owner_slot'], 0x3000)
        self.assertEqual([call.args[0] for call in view.method.call_args_list], [400, 401, 402, 403])
        self.assertIsNone(result['expanded'])
        self.assertFalse(result['expanded_semantics_verified'])
        self.assertFalse(result['product_eligible'])

    def test_missing_duplicate_other_namespace_and_accessor_are_rejected_before_reads(self):
        for mutate in (lambda d: d['methods'].pop(),
                       lambda d: d['methods'].append(deepcopy(d['methods'][0])),
                       lambda d: d['methods'][0]['qname'].update(namespace_kind_low4=0),
                       lambda d: d['methods'][0]['qname'].update(namespace_uri='other'),
                       lambda d: d['methods'][0]['binding'].update(storage_kind=14),
                       lambda d: d['methods'][0].update(declaring_relationship_verified=False),
                       lambda d: d.update(display_bridge_roundtrip_verified=False),
                       lambda d: d['methods'][0].update(method_id=True)):
            data = metadata()
            mutate(data)
            with patch.object(module, 'OriginalABC') as factory, self.assertRaises(ValueError):
                self.read(data)
            factory.assert_not_called()

    def test_only_decoder_capability_limits_preserve_body_as_unknown(self):
        for reason in ('input_opcode_unsupported:0x03:0', 'input_instruction_limit_exceeded',
                       'input_symbol_limit_exceeded'):
            with self.subTest(reason=reason), patch.object(module, 'OriginalABC'), \
                 patch.object(module, 'read_input_instruction_symbols',
                              side_effect=module.OriginalABCError(reason)):
                result = self.read(metadata())
            self.assertTrue(all(row['state'] == 'original_body_only_symbols_unsupported'
                                for row in result['methods']))
            self.assertFalse(result['product_eligible'])

    def test_read_owner_and_malformed_body_failures_abort_every_method(self):
        for reason in ('input_operand_truncated', 'input_string_index_invalid', 'owner_anchor_mismatch'):
            with self.subTest(reason=reason), patch.object(module, 'OriginalABC'), \
                 patch.object(module, 'read_input_instruction_symbols',
                              side_effect=module.OriginalABCError(reason)), self.assertRaisesRegex(ValueError, reason):
                self.read(metadata())


if __name__ == '__main__':
    unittest.main()
