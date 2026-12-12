"""Invented SessionPanel focus branches and same-packet late text."""
import unittest

from native.test_session_panel_semantics import SessionPanelMemory
from elite_access.native_client import NativeReadError
from native.current_menu_probe import Limits, number
from native.home_discovery import HomeDiscoveryPacket
from native.late_text_probe import read_late_text
from native.menu_discovery import TEXT_COLLECTION_CONTRACT
from native.menu_watch_probe import WatchReads
from native.session_panel_actions import (
    BACK_BUTTON, BACK_CONTAINER, BACK_SKIN, FOCUS_BOX, INFO_BUTTON, INFO_PANE, INFO_SKIN, read_session_action,
)
from native.session_panel_semantics import SESSION_PANEL


class ActionMemory(SessionPanelMemory):
    def __init__(self, *, back=False):
        super().__init__()
        self.set_traits(self.panel_info, self.make_traits(SESSION_PANEL, [('list', 3, 0x288),
                                                                        ('infoPane', 3, 0x2a0),
                                                                        ('back', 3, 0x2a8)]))
        pane_fields = [('_isFocused', 5, 0x230), ('_isChildFocused', 5, 0x231)]
        self.pane = self.attach(self.node(), self.make_traits(INFO_PANE, pane_fields))
        self.box = self.attach(self.node(), self.make_traits(FOCUS_BOX, pane_fields +
                                                             [('_parentFocusElement', 3, 0x270)]))
        self.button = self.attach(self.node(), self.make_traits(INFO_BUTTON, [('_isFocused', 5, 0x230),
            ('_parentFocusElement', 3, 0x270), ('_skin', 3, 0x280)]))
        self.skin = self.attach(self.node(), self.make_traits(INFO_SKIN, [('labelField', 3, 0x240)]))
        self.label = self.attach(self.node(kind='text'), self.basic_t, text=True)
        self.link(self.panel_info, 0x2a0, self.pane)
        self.link(self.button, 0x270, self.box)
        self.link(self.box, 0x270, self.pane)
        self.link(self.button, 0x280, self.skin)
        self.link(self.skin, 0x240, self.label)
        self.pack(number(self.pane['as3']) + 0x230, '<2B', 0, 1)
        self.pack(number(self.box['as3']) + 0x230, '<2B', 0, 1)
        self.pack(number(self.button['as3']) + 0x230, '<B', 1)
        self.pack(number(self.menu_info['as3']) + 0x230, '<2B', 0, 0)
        # The remembered index can still be nonzero when this branch has no focus.
        self.pack(number(self.menu_info['as3']) + 0x240, '<i', 1)
        self.set_children(self.panel_d, [self.menu_d, number(self.pane['display'])])
        self.set_children(number(self.pane['display']), [number(self.box['display'])])
        self.set_children(number(self.box['display']), [number(self.button['display'])])
        self.set_children(number(self.button['display']), [number(self.skin['display'])])
        self.set_children(number(self.skin['display']), [number(self.label['display'])])
        self.old_buffer = self.set_text(number(self.label['display']), 'Old tutorial label')
        self.named = self.button
        if back:
            self.container = self.attach(self.node(), self.make_traits(BACK_CONTAINER, pane_fields +
                                                                       [('_parentFocusElement', 3, 0x270)]))
            self.back = self.attach(self.node(), self.make_traits(BACK_BUTTON, [('_isFocused', 5, 0x230),
                ('_parentFocusElement', 3, 0x270), ('_skin', 3, 0x280)]))
            back_skin = self.attach(self.node(), self.make_traits(BACK_SKIN, [('labelField', 3, 0x240)]))
            self.back_label = self.attach(self.node(kind='text'), self.basic_t, text=True)
            self.named = dict(self.back)
            self.link(self.panel_info, 0x2a8, self.back)
            self.link(self.back, 0x270, self.container)
            self.link(self.container, 0x270, self.panel_info)
            self.link(self.back, 0x280, back_skin)
            self.link(back_skin, 0x240, self.back_label)
            self.pack(number(self.pane['as3']) + 0x230, '<2B', 0, 0)
            self.pack(number(self.box['as3']) + 0x230, '<2B', 0, 0)
            self.pack(number(self.button['as3']) + 0x230, '<B', 0)
            self.pack(number(self.container['as3']) + 0x230, '<2B', 0, 1)
            self.pack(number(self.back['as3']) + 0x230, '<B', 1)
            self.set_children(self.panel_d, [self.menu_d, number(self.pane['display']),
                                             number(self.container['display'])])
            self.set_children(number(self.container['display']), [number(self.back['display'])])
            self.set_children(number(self.back['display']), [number(back_skin['display'])])
            self.set_children(number(back_skin['display']), [number(self.back_label['display'])])
            self.set_text(number(self.back_label['display']), 'Cancel')

    def action(self):
        limits = Limits(max_requests=12000, max_seconds=20)
        self.begin(limits.max_requests, 20000)
        reads = WatchReads(self, limits)
        reads.pending_late_texts, reads.pending_text_validators = [], []
        packet = HomeDiscoveryPacket(reads, self.module_base)
        chain = {'root': hex(self.root), 'root_owner_slot': hex(self.stage + 0x110)}
        discovered = packet.collect_current_chain(chain, defer_text=True)
        assert discovered['view_class'] == SESSION_PANEL
        return read_session_action(packet, chain, self.named), reads


class SessionPanelActionTests(unittest.TestCase):
    def test_owned_info_pane_with_current_late_label_and_inactive_list(self):
        memory = ActionMemory()
        result, reads = memory.action()
        self.assertEqual(result['status'], 'supported_session_action')
        self.assertEqual(result['action_scope'], 'info_pane')
        self.assertEqual(result['text_collection_contract'], TEXT_COLLECTION_CONTRACT)
        self.assertEqual(result['info_pane']['as3'], memory.pane['as3'])
        self.assertEqual(result['logical_info_pane']['as3'], memory.pane['as3'])
        self.assertNotEqual(result['logical_info_pane']['owner_slot'], result['info_pane']['owner_slot'])
        self.assertEqual(result['button_parent_binding']['value'], memory.box['as3'])
        self.assertEqual(result['box_parent_binding']['value'], memory.pane['as3'])
        self.assertTrue(all(not field['value'] for field in result['list']['fields'].values()))
        self.assertEqual(len(result['action_display_memberships']), len(result['action_display_path']) - 1)
        selected = result['focused_candidate']
        self.assertIsNone(selected['label'])
        self.assertEqual(len(reads.pending_late_texts), 1)
        reads.recheck()
        self.assertNotIn(memory.old_buffer, (key[0] for key in reads.saved))
        memory.set_text(number(memory.label['display']), 'Start Tutorial')
        packet, item, row, field = reads.pending_late_texts[0]
        self.assertIs(row, selected)
        proof = read_late_text(packet, item, io=reads)
        self.assertTrue(proof['dependency_rechecks_complete'])
        self.assertEqual(proof['text'], 'Start Tutorial')
        row[field] = proof['text']
        row[field + '_state'] = 'observed_text_pending_native_end'
        row[field + '_late_observation'] = proof
        for validate in reads.pending_text_validators:
            validate()
        self.assertTrue(memory.end()['validated'])

    def test_conflicting_list_or_missing_child_focus_rejected(self):
        for branch, offset, value, error in (
                ('menu_info', 0x230, 1, 'session_action_list_still_focused'),
                ('menu_info', 0x231, 1, 'session_action_list_still_focused'),
                ('pane', 0x231, 0, 'session_action_info_pane_focus_unverified'),
                ('box', 0x231, 0, 'session_action_parent_focus_unverified'),
                ('button', 0x230, 0, 'session_action_button_focus_unverified')):
            with self.subTest(branch=branch, offset=offset):
                memory = ActionMemory()
                memory.pack(number(getattr(memory, branch)['as3']) + offset, '<B', value)
                with self.assertRaisesRegex(ValueError, error):
                    memory.action()

    def test_same_class_foreign_pane_rejected(self):
        memory = ActionMemory()
        foreign = memory.attach(memory.node(), number(memory.pane['traits']))
        memory.link(memory.box, 0x270, foreign)
        with self.assertRaisesRegex(ValueError, 'current_as3_identity_differs_from_plan'):
            memory.action()

    def test_parent_pointer_without_actual_child_membership_rejected(self):
        memory = ActionMemory()
        memory.set_children(number(memory.box['display']), [memory.node()])
        with self.assertRaisesRegex(ValueError, 'current_parent_child_membership_missing'):
            memory.action()

    def test_late_label_owner_replacement_never_provides_a_label(self):
        memory = ActionMemory()
        result, reads = memory.action()
        reads.recheck()
        memory.pack(number(memory.label['owner_slot']), '<Q', 0)
        packet, item, row, _ = reads.pending_late_texts[0]
        with self.assertRaisesRegex(NativeReadError, 'owner_anchor_mismatch'):
            read_late_text(packet, item, io=reads)
        self.assertIs(row, result['focused_candidate'])
        self.assertIsNone(row['label'])
        self.assertNotIn('label_late_observation', row)

    def test_cancel_is_panel_owned_and_uses_late_text_with_other_branches_inactive(self):
        memory = ActionMemory(back=True)
        result, reads = memory.action()
        self.assertEqual(result['action_scope'], 'panel_back')
        self.assertEqual(result['back_binding']['value'], memory.back['as3'])
        self.assertEqual(result['focused_candidate']['owner_slot'], memory.back['owner_slot'])
        self.assertNotEqual(result['focused_candidate']['owner_slot'], memory.named['owner_slot'])
        self.assertEqual(result['container']['as3'], memory.container['as3'])
        self.assertEqual(result['logical_panel']['as3'], result['panel']['as3'])
        self.assertEqual(result['container_parent_binding']['value'], result['panel']['as3'])
        for key in ('info_pane', 'list'):
            self.assertTrue(all(not field['value'] for field in result[key]['fields'].values()))
        reads.recheck()
        packet, item, row, field = reads.pending_late_texts[0]
        proof = read_late_text(packet, item, io=reads)
        self.assertEqual(proof['text'], 'Cancel')
        self.assertTrue(proof['dependency_rechecks_complete'])
        self.assertIs(row, result['focused_candidate'])

    def test_cancel_rejects_live_info_focus_or_same_class_foreign_back(self):
        for change, error in (('pane', 'session_action_info_pane_focus_unverified'),
                              ('back', 'current_as3_identity_differs_from_plan'),
                              ('panel', 'current_as3_identity_differs_from_plan')):
            with self.subTest(change=change):
                memory = ActionMemory(back=True)
                if change == 'pane':
                    memory.pack(number(memory.pane['as3']) + 0x231, '<B', 1)
                elif change == 'back':
                    other = memory.attach(memory.node(), number(memory.back['traits']))
                    memory.link(memory.panel_info, 0x2a8, other)
                else:
                    other = memory.attach(memory.node(), number(memory.panel_info['traits']))
                    memory.link(memory.container, 0x270, other)
                with self.assertRaisesRegex(ValueError, error):
                    memory.action()


if __name__ == '__main__':
    unittest.main()
