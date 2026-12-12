"""Synthetic current panel and footer bytes, with the actual late text reader."""
import unittest
from unittest.mock import patch

from native.test_help_menu_probe import HelpMemory
from native import registered_ui_probe as probe
from native.current_menu_probe import Limits, number
from native.late_text_probe import read_late_text
from native.menu_watch_probe import WatchReads


class BackMemory(HelpMemory):
    def __init__(self, panel_class='components.panels::HMenuPanelThin'):
        super().__init__(1)
        panel = self.make_traits(panel_class, [('menu', 3, 0x270), ('back', 3, 0x278)])
        button = self.make_traits(probe.BACK_BUTTON_CLASS, [('_parentFocusElement', 3, 0x1a8),
            ('_skin', 3, 0x208), ('_isFocused', 5, 0x19a)])
        wrapper = self.make_traits('core.components::Container', [('_parentFocusElement', 3, 0x250)])
        skin = self.make_traits(probe.BACK_SKIN_CLASS, [('labelField', 3, 0x288)])
        self.panel_info = self.attach(self.panel_d, panel)
        self.wrapper, self.button, self.skin = (self.attach(self.node(), traits) for traits in (wrapper, button, skin))
        self.label = self.attach(self.node(kind='text'), self.basic_t, text=True)
        self.link(self.panel_info, 0x270, self.menu_info)
        self.link(self.panel_info, 0x278, self.button)
        self.link(self.button, 0x1a8, self.wrapper)
        self.link(self.wrapper, 0x250, self.panel_info)
        self.link(self.button, 0x208, self.skin)
        self.link(self.skin, 0x288, self.label)
        self.set_children(self.panel_d, [self.menu_d, number(self.wrapper['display'])])
        self.set_children(number(self.wrapper['display']), [number(self.button['display'])])
        self.set_children(number(self.button['display']), [number(self.skin['display'])])
        self.set_children(number(self.skin['display']), [number(self.label['display'])])
        self.pack(number(self.menu_info['as3']) + 0x230, '<2B', 0, 0)
        self.pack(number(self.button['as3']) + 0x19a, '<B', 1)
        self.buffer = self.set_text(number(self.label['display']), 'First footer')

    def collect_details(self, *, named=None):
        limits = Limits(max_requests=12000, max_seconds=20)
        self.begin(limits.max_requests, 20000)
        reads = WatchReads(self, limits)
        reads.pending_late_texts = []
        reads.pending_text_validators = []
        chain = {'root': hex(self.root), 'root_owner_slot': hex(self.stage + 0x110)}
        named = self.button if named is None else named
        route = {'chain': chain, 'callback_registry': {'methods': {'OnInputButton': {'callbacks': [
            {'target': {'method': {'abc_file': '0x80000', 'abc_file_owner_slot': '0x80008'}}}]}}}}
        with patch.object(probe, 'RegisteredInputPacket') as input_route, \
                patch.object(probe, 'read_focus_manager_current', return_value={'current_focus': named}):
            input_route.return_value.collect.return_value = route
            result = probe.current_details(reads, self.module_base, chain, 'MainMenuApp')
        return result, reads

    def details(self, *, named=None, before_late=lambda: None):
        result, reads = self.collect_details(named=named)
        packet, text, target, field = reads.pending_late_texts.pop()
        assert field == 'label' and target is result['menu'] and target['label'] is None
        assert not any(address == self.buffer for address, *_ in self.requests)
        reads.recheck()
        before_late()
        observation = read_late_text(packet, text, io=reads)
        self.end()
        return result, observation


class HorizontalBackTests(unittest.TestCase):
    def test_focused_card_uses_existing_order_instead_of_footer(self):
        for panel_class, expected in (('components.panels::HMenuPanelThin', 'supported_options'),
                                      ('components.panels::HMenuPanel', 'supported_help')):
            with self.subTest(panel_class=panel_class):
                memory = BackMemory(panel_class)
                memory.pack(number(memory.menu_info['as3']) + 0x231, '<B', 1)
                memory.pack(number(memory.button['as3']) + 0x19a, '<B', 0)
                result, reads = memory.collect_details(named=memory.rows[0])
                self.assertEqual(result['menu_state'], expected)
                self.assertTrue(result['named_and_content_focus_agree'])
                self.assertEqual(result['menu']['focused_index_zero_based'], 0)
                self.assertEqual(result['menu']['current_renderer_count'], 1)
                self.assertEqual([field for _, _, _, field in reads.pending_late_texts], ['label'])

    def test_full_panel_footer_uses_same_exact_owned_path(self):
        memory = BackMemory('components.panels::HMenuPanel')
        result, text = memory.details()
        self.assertEqual(result['menu_state'], 'supported_horizontal_back')
        self.assertEqual(result['menu']['logical_panel']['class']['qualified_name'], 'components.panels::HMenuPanel')
        self.assertEqual(result['menu']['focused_candidate']['as3'], memory.button['as3'])
        self.assertEqual(text['text'], 'First footer')

    def test_other_panel_class_cannot_reuse_footer_even_with_same_fields(self):
        memory = BackMemory('fixture::OtherPanel')
        result, reads = memory.collect_details()
        self.assertEqual(result['menu_state'], 'unsupported_view')
        self.assertFalse(result['named_and_content_focus_agree'])
        self.assertEqual(reads.pending_late_texts, [])

    def test_full_panel_requires_both_inactive_card_flags_and_its_own_focused_footer(self):
        for mismatch in ('card_self', 'card_child', 'owned_back'):
            with self.subTest(mismatch=mismatch):
                memory = BackMemory('components.panels::HMenuPanel')
                if mismatch == 'owned_back':
                    decoy = memory.attach(memory.node(), number(memory.button['traits']))
                    memory.link(memory.panel_info, 0x278, decoy)
                    expected = 'current_as3_identity_differs'
                else:
                    offset = 0x230 if mismatch == 'card_self' else 0x231
                    memory.pack(number(memory.menu_info['as3']) + offset, '<B', 1)
                    expected = 'card_branch_has_focus'
                with self.assertRaisesRegex(ValueError, expected):
                    memory.details()

    def test_same_footer_and_textfield_can_change_label_between_packets(self):
        memory = BackMemory()
        first, old = memory.details()
        encoded = ('Other footer' + '\0').encode('utf-16-le')
        memory.data[memory.buffer:memory.buffer + len(encoded)] = encoded
        memory.requests.clear()
        second, current = memory.details()
        self.assertEqual(first['menu_state'], 'supported_horizontal_back')
        self.assertTrue(first['named_and_content_focus_agree'])
        self.assertFalse(first['global_current_focus_verified'])
        self.assertFalse(first['menu']['product_eligible'])
        self.assertEqual(first['menu']['focused_candidate'], second['menu']['focused_candidate'])
        self.assertEqual(old['instance'], current['instance'])
        self.assertEqual(old['text'], 'First footer')
        self.assertEqual(current['text'], 'Other footer')
        self.assertTrue(current['dependency_rechecks_complete'])

    def test_other_receiver_other_parent_or_competing_card_focus_cannot_supply_footer(self):
        for mismatch in ('focus', 'parent', 'card', 'button'):
            with self.subTest(mismatch=mismatch):
                memory = BackMemory()
                named = dict(memory.button)
                if mismatch == 'focus':
                    named['as3'] = memory.rows[0]['as3']
                    expected = 'current_as3_identity_differs'
                elif mismatch == 'parent':
                    memory.pack(number(memory.wrapper['as3']) + 0x250, '<Q', number(memory.menu_info['as3']))
                    expected = 'current_as3_identity_differs'
                elif mismatch == 'card':
                    memory.pack(number(memory.menu_info['as3']) + 0x231, '<B', 1)
                    expected = 'card_branch_has_focus'
                else:
                    memory.pack(number(memory.button['as3']) + 0x19a, '<B', 0)
                    expected = 'button_focus_unverified'
                with self.assertRaisesRegex(ValueError, expected):
                    memory.details(named=named)

    def test_changes_during_late_body_recheck_reject_the_footer(self):
        memory = BackMemory()
        def mutate_after_first_body_read():
            def on_read(address, _size, count):
                if address == memory.buffer and count == 2:
                    memory.data[address] = ord('x')
            memory.on_read = on_read
        with self.assertRaisesRegex(ValueError, 'packet_value_changed'):
            memory.details(before_late=mutate_after_first_body_read)
