"""QName identity composition tests; no game or VM calls."""
import copy
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from native import button_focus_scope as module


class ButtonScopeTests(unittest.TestCase):
    def setUp(self):
        self.io = SimpleNamespace(phase='scope', read=Mock())
        self.focus = {'as3': '0x70000', 'owner_slot': '0x80000', 'traits': '0x90000',
                      'display': '0xa0000', 'class': {'qualified_name': module.BUTTON}}
        self.menu = {**self.focus, 'as3': '0xb0000', 'class': {'qualified_name': 'core.components::HMenu'}}
        self.scope = {'build_id': module.BUILD_ID, 'state': 'pending_caller_packet_validation',
            'expected_owned_scope_identity_matched': True, 'bubble_original_control_flow_verified': True,
            'rule_conditions': {'locked_globally': False},
            'all_helper_callback_dependencies_rechecked': True, 'current_focus': self.focus,
            'propagation_ceiling': copy.deepcopy(self.menu), 'current_methods': {
                'bubbleInputThroughFocusChain': {'abc_file': '0xc0000', 'abc_file_owner_slot': '0xd0000',
                    'original_body': {'code_sha256': module.BUBBLE_SHA256},
                    'instruction_symbols': {'instructions': [
                        {'offset': 174, 'name': 'getproperty', 'multiname': {'current': 'symbol'}}]}}}}
        self.result = {'state': 'pending_caller_packet_validation', 'getter_field_representation_verified': True,
            'current_parent_reference_verified': True, 'expected_parent_identity_verified': True,
            'all_helper_callback_dependencies_rechecked': True, 'product_eligible': False,
            'metadata': {'methods': [{'binding': {'name_node': '0xe0000', 'namespace_pointer': '0xf0000'}}]}}
        self.qname = {'interned_name': {'node': '0xe0000'}, 'namespace': {'address': '0xf0000'}}

    def gather(self, *, qname=None):
        packet = Mock(); packet.instance.side_effect = [self.focus, self.menu]
        view = Mock(); view.q.return_value = 0x110000
        with patch.object(module, 'ControlOptionsPacket', return_value=packet), \
                patch.object(module, 'read_button_parent_focus', return_value=self.result) as parent, \
                patch.object(module, 'DomainReader', return_value=view), \
                patch.object(module, '_qname', return_value=qname or self.qname) as symbol:
            result = module.read_button_scope_relation(self.io, 0x100000, {}, self.scope, self.menu)
        parent.assert_called_once_with(packet, {}, self.focus, expected_parent=self.menu)
        return result, view, symbol

    def test_same_current_interned_name_and_namespace_prove_only_local_boundary(self):
        result, view, symbol = self.gather()
        self.assertTrue(result['logical_propagation_boundary_verified'])
        self.assertTrue(result['interface_qname_identity_verified'])
        self.assertEqual(result['logical_chain_scope'], 'current_button_to_owned_propagation_ceiling_only')
        self.assertFalse(result['product_eligible'])
        self.assertFalse(result['caller_interface_qname_identity_required'])
        view.finish.assert_called_once()
        self.assertEqual(symbol.call_args.args[-3:], ('parentFocusElement', 0, 'core.focus:IFocusElement'))

    def test_same_text_with_different_current_name_or_namespace_is_rejected(self):
        for key, field in (('interned_name', 'node'), ('namespace', 'address')):
            value = copy.deepcopy(self.qname); value[key][field] = '0x120000'
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'identity_mismatch'):
                self.gather(qname=value)

    def test_unknown_getter_is_not_changed_to_a_verified_boundary(self):
        self.result = {'state': 'unknown', 'reason': 'unsupported_getter', 'product_eligible': False}
        result, view, symbol = self.gather()
        self.assertEqual(result['state'], 'unknown')
        self.assertFalse(result['logical_propagation_boundary_verified'])
        symbol.assert_not_called(); view.finish.assert_not_called()

    def test_global_current_element_lock_does_not_claim_parent_propagation_boundary(self):
        self.scope['rule_conditions']['locked_globally'] = True
        result, *_ = self.gather()
        self.assertTrue(result['interface_qname_identity_verified'])
        self.assertFalse(result['logical_propagation_boundary_verified'])
        self.assertEqual(result['logical_boundary_reason'], 'global_lock_current_element_only')

    def test_changed_ceiling_or_unverified_scope_is_rejected_before_getter(self):
        for key, value in (('expected_owned_scope_identity_matched', False),
                           ('all_helper_callback_dependencies_rechecked', False)):
            current = copy.deepcopy(self.scope); self.scope[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'contract_required'):
                self.gather()
            self.scope = current
        self.scope['propagation_ceiling']['as3'] = '0x130000'
        with self.assertRaisesRegex(ValueError, 'ceiling_mismatch'):
            self.gather()

    def test_late_qname_recheck_failure_propagates_without_positive_result(self):
        packet = Mock(); packet.instance.side_effect = [self.focus, self.menu]
        view = Mock(); view.q.return_value = 0x110000
        view.finish.side_effect = ValueError('current_cache_changed')
        with patch.object(module, 'ControlOptionsPacket', return_value=packet), \
                patch.object(module, 'read_button_parent_focus', return_value=self.result), \
                patch.object(module, 'DomainReader', return_value=view), \
                patch.object(module, '_qname', return_value=self.qname), \
                self.assertRaisesRegex(ValueError, 'current_cache_changed'):
            module.read_button_scope_relation(self.io, 0x100000, {}, self.scope, self.menu)
        self.assertFalse(self.result['logical_propagation_boundary_verified'])


if __name__ == '__main__':
    unittest.main()
