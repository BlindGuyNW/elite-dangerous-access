"""Independent integration gates with invented registry and native end fixtures."""
import unittest
from unittest.mock import Mock, patch

from native import registered_ui_probe as probe
from native.test_registered_dialog_text import RegisteredDialogMemory


class IntegrationTests(unittest.TestCase):
    def test_current_details_dispatches_training_opt_in_only_when_requested(self):
        chain = {'root': '0x10000', 'root_owner_slot': '0x10008'}
        method = {'abc_file': '0x20000', 'abc_file_owner_slot': '0x20008'}
        packet = Mock()
        packet.collect.return_value = {'chain': chain, 'callback_registry': {
            'methods': {'OnInputButton': {'callbacks': [{'target': {'method': method}}]}}}}
        graph = Mock(artifacts={})
        graph.collect_current_chain.return_value = {'status': 'unsupported_view', 'view_class': probe.SESSION_PANEL}
        focus = {'current_focus': {'class': {'qualified_name': probe.SESSION_ROW}}}
        for options, forwarded in (({}, {}), ({'training_list_impl': True}, {'training_list_impl': True}),
                                   ({'training_list_impl': True, 'training_provider_selection': True},
                                    {'training_list_impl': True, 'training_provider_selection': True})):
            with (
                self.subTest(options=options),
                patch.object(probe, 'RegisteredInputPacket', return_value=packet),
                patch.object(probe, 'read_focus_manager_current', return_value=focus),
                patch.object(probe, 'HomeDiscoveryPacket', return_value=graph),
                patch.object(probe, 'read_session_list', return_value={'status': 'supported_session_list'}) as read_list,
                patch.object(probe, 'require_main_menu_focus_agreement', return_value=True),
            ):
                result = probe.current_details(Mock(), 0x140000000, chain, 'MainMenuApp', **options)
                read_list.assert_called_once_with(graph, chain, focus['current_focus'], **forwarded)
                self.assertIs(result['global_current_focus_verified'], False)

    def test_provider_diagnostic_nested_candidate_requires_exact_same_native_end(self):
        for mode in ('valid', 'wrong_end', 'wrong_receipt', 'foreign_packet', 'unsupported_scope'):
            with self.subTest(mode=mode):
                memory = RegisteredDialogMemory()
                memory.pack(memory.app_t + 0xe0, '<Q', memory.string('MainMenuApp'))
                if mode == 'wrong_end':
                    memory.end_override['identity_and_file_verified_at_end'] = False
                if mode == 'wrong_receipt':
                    memory.end_override['commands'] = 0
                components = [{'manager': hex(memory.ui_manager), 'component': hex(memory.ui_component),
                               'manager_owner_slot': hex(memory.resource + 0x100)}]

                def details(io, base, chain, root_class, **flags):
                    self.assertEqual(root_class, 'MainMenuApp')
                    self.assertIs(flags['training_provider_selection'], True)
                    self.assertIs(flags['training_list_impl'], True)
                    self.assertIs(flags['input_listeners'], True)
                    packet_id = io.session.packet_id + int(mode == 'foreign_packet')
                    receipt = {'kind': 'current_training_list_impl_research', 'product_eligible': False,
                               'native_end_verified': False, 'all_dependencies_rechecked': True,
                               'native_packet_id': packet_id, 'selected': None,
                               'selection_route': {'provider_selection': {'selected': None,
                                   'selected_visible_index_candidate': 1, 'product_eligible': False}}}
                    return {'menu_state': 'unsupported' if mode == 'unsupported_scope' else 'supported_session_list',
                            'menu': {'training_list_impl_research': receipt}}

                with (
                    patch.object(probe, 'read_ui_scheduler_components', return_value={'components': components}),
                    patch.object(probe, 'current_details', side_effect=details),
                    patch.object(probe, 'attach_focus_input_scope'),
                    patch.object(probe, 'attach_input_route_gate'),
                ):
                    result = probe.probe_registered_ui(memory, game=memory.game, session_id='fixture',
                        details=True, focus_input_scope=True, training_list_impl=True, training_provider_selection=True)
                self.assertIs(result['complete'], mode == 'valid', result.get('error'))
                self.assertFalse(result['product_eligible'])
                if mode == 'valid':
                    training = result['candidates'][0]['details']['menu']['training_list_impl_research']
                    self.assertIs(training['native_end_verified'], True)
                    self.assertIsNone(training['selected'])
                    self.assertIsNone(training['selection_route']['provider_selection']['selected'])
                else:
                    self.assertNotIn('candidates', result)
                    self.assertNotIn('training_list_impl_research', repr(result))


if __name__ == '__main__':
    unittest.main()
