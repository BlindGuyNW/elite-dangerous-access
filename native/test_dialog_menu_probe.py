"""Invented current dialog memory; no process, input, game image or NVDA access."""
import struct
import unittest
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from native.test_help_menu_probe import HelpMemory
from native.dialog_menu_probe import (BUILD_ID, HANDLE_AUX, HANDLE_VTABLE, HANDLER_CLASS,
    OWNER_AUX, OWNER_VTABLE, VT, join_timeline_focus, main, probe_dialog)
from native.movie_timeline import DEFINITION_VTABLE_RVA
from native.ui_button_ownership import (BUTTON_GROUP_VTABLE_RVA, COMPONENT_VTABLE_RVAS,
    MANAGER_VTABLE_RVA)


def current_behavior_stub(read, *, build_id, module_base, as3, as3_owner_slot, expected_display,
                          include_predicate=False):
    # Method decoding itself has independent byte fixtures. This double still
    # requires the real current renderer owner and display link from this packet.
    actual_display = struct.unpack('<Q', read(as3 + 0x88, 8, as3_owner_slot, as3, 0x90))[0]
    if actual_display != expected_display:
        raise ValueError('stub_wrong_current_display')
    result = {'methods': {'focusOn': {'labels': ['focus', 'focusDisabled']},
                        'focusOff': {'labels': ['idle', 'disabled']}}, 'product_eligible': False}
    if include_predicate:
        # This integration double stands in for separately tested current ABC
        # metadata. The real dynamic property decoder is still exercised.
        node = struct.unpack('<Q', read(as3 + 0xc0, 8, as3_owner_slot, as3, 0xc8))[0]
        result['predicate'] = {'property_name': 'selectable', 'name_node': hex(node),
                               'name_owner_slot': hex(as3 + 0xc0)}
        result['data_binding'] = {'offset': 0xe0}
    return result


class DialogMemory(HelpMemory):
    def __init__(self, count=2, focus_offset=0x118):
        super().__init__(1)
        self.owner = self.alloc(0x380)
        self.dialog_handle = self.alloc(24)
        self.pack(self.owner, '<Q', self.module_base + OWNER_VTABLE)
        self.pack(self.owner + 0x20, '<Q', self.module_base + OWNER_AUX)
        self.pack(self.owner + 0x88, '<Q', self.module_base + VT['wrapper'])
        self.pack(self.owner + 0xb0, '<Q', self.resource)
        self.pack(self.owner + 0x108, '<Q', self.dialog_handle)
        self.pack(self.dialog_handle, '<3Q', self.module_base + HANDLE_VTABLE,
                  self.resource, self.module_base + HANDLE_AUX)
        self.app_t = self.make_traits('DialogBoxApp', [('_dialogBox', 3, 0x1d0),
            ('isOpen', 5, 0x1b0), ('isClosing', 5, 0x1b1)])
        self.box_t = self.make_traits('components::DialogBox', [('titleField', 3, 0x1a8),
            ('dialogText', 3, 0x1b8), ('dialogButtonList', 3, 0x1d8)])
        self.list_t = self.make_traits('components::DialogButtonList', [('_allItemRenderers', 3, 0x248),
            ('_focusInputHandler', 3, 0x258), ('_current', 6, 0x270), ('_isFocused', 5, 0x278)])
        self.button_t = self.make_traits('components::DialogButton', [('labelField', 3, 0x1e8)])
        self.focus_offset = focus_offset
        self.handler_t = self.make_traits(HANDLER_CLASS, [('_focusedItem', 3, focus_offset),
            ('_defaultIndex', 6, 0x124)])
        self.app = self.attach(self.root, self.app_t)
        self.box_d, self.list_d, self.inner_list_d = self.node(), self.node(), self.node()
        self.box = self.attach(self.box_d, self.box_t)
        self.list_info = self.attach(self.list_d, self.list_t)
        self.link(self.app, 0x1d0, self.box)
        self.link(self.box, 0x1d8, self.list_info)
        self.pack(int(self.app['as3'], 0) + 0x1b0, '<2B', 1, 0)
        self.set_children(self.root, [self.box_d])
        self.set_children(self.list_d, [self.inner_list_d])
        self.title_wrapper = self.node()
        self.title_leaf, self.body_leaf = self.node(kind='text'), self.node(kind='text')
        self.title_info = self.attach(self.title_wrapper, self.basic_t)
        self.body_info = self.attach(self.body_leaf, self.basic_t, text=True)
        self.link(self.box, 0x1a8, self.title_info)
        self.link(self.box, 0x1b8, self.body_info)
        self.set_children(self.title_wrapper, [self.title_leaf])
        self.set_children(self.box_d, [self.title_wrapper, self.body_leaf, self.list_d])
        self.set_text(self.title_leaf, 'Fixture confirmation')
        self.set_text(self.body_leaf, 'An independent invented description.')
        self.dialog_rows, self.dialog_labels, self.dialog_buffers = [], [], []
        for i in range(count):
            display, label_d = self.node(), self.node(kind='text')
            row, label = self.attach(display, self.button_t), self.attach(label_d, self.basic_t, text=True)
            self.link(row, 0x1e8, label)
            self.set_children(display, [label_d])
            self.dialog_buffers.append(self.set_text(label_d, ('Confirm', 'Back')[i % 2] + str(i // 2)))
            self.dialog_rows.append(row)
            self.dialog_labels.append(label_d)
        self.set_children(self.inner_list_d, [int(row['display'], 0) for row in self.dialog_rows])
        self.pack(int(self.list_info['as3'], 0) + 0x248, '<Q', self.vector)
        self.set_logical_rows(self.dialog_rows)
        self.handler = self.alloc(0x180)
        self.pack(self.handler, '<Q', self.module_base + 0x04ea6dd0)
        self.pack(self.handler + 0x28, '<Q', self.handler_t)
        self.pack(int(self.list_info['as3'], 0) + 0x258, '<Q', self.handler)
        # The observed list field stayed zero while the actual handler changed.
        self.pack(int(self.list_info['as3'], 0) + 0x270, '<i', 0)
        self.pack(int(self.list_info['as3'], 0) + 0x278, '<B', 0)
        self.pack(self.handler + 0x124, '<i', 3)
        self.set_dialog_focus(0 if count else None)
        self.command_id, self.requests, self.counts = 0, [], {}

    def set_dialog_focus(self, index):
        self.pack(self.handler + self.focus_offset, '<Q', int(self.dialog_rows[index]['as3'], 0) if index is not None else 0)

    def add_timelines(self, frames=(14, 9)):
        definition, table = self.alloc(0x30), self.alloc(0x10 + 32 * 4)
        self.pack(definition, '<Q', self.module_base + DEFINITION_VTABLE_RVA)
        self.pack(definition + 0x28, '<Q', table)
        self.pack(table, '<QQ', 3, 3)
        for i in range(4):
            self.pack(table + 0x10 + 32 * i, '<q', -2)
        for i, (name, frame) in enumerate((('disabled', 0), ('idle', 5), ('focus', 10))):
            storage = self.alloc(0x90)
            raw = name.encode('utf-8') + b'\0'
            self.data[storage + 12:storage + 12 + len(raw)] = raw
            self.pack(table + 0x10 + 32 * i, '<qQQII', -1, 0, storage | 1, frame, 0)
        for row, frame in zip(self.dialog_rows, frames, strict=True):
            self.pack(int(row['display'], 0) + 0x110, '<QII', definition, 1, frame)
        return definition, table

    def capture_dialog(self, **kwargs):
        return probe_dialog(self, owner=self.owner, game=self.game, session_id='fixture-dialog', **kwargs)

    def add_button_ownership(self):
        old = self.resource
        self.resource = self.alloc(0x488)
        self.data[self.resource:self.resource + 0x3b0] = self.data[old:old + 0x3b0]
        for slot in (self.wrapper + 0x28, self.handle + 8, self.owner + 0xb0, self.dialog_handle + 8):
            self.pack(slot, '<Q', self.resource)
        self.ui_manager, self.ui_component = self.alloc(0x798), self.alloc(0x158)
        metadata, node = self.alloc(0x20), self.alloc(24)
        self.pack(self.resource + 0x100, '<QQ', self.ui_manager, metadata)
        self.pack(self.resource + 0xe0, '<Q', 8)
        self.pack(self.resource + 0x478, '<B', 1)
        self.pack(metadata + 0x14, '<h2xf', -15, 0.0)
        self.pack(self.ui_manager, '<Q', self.module_base + MANAGER_VTABLE_RVA)
        self.pack(self.ui_manager + 0x760, '<Q', self.ui_component)
        self.pack(self.ui_manager + 0x790, '<Q', self.ui_component + 0x58)
        self.pack(self.owner + 0x98, '<Q', self.ui_component + 0x58)
        for offset, vtable in COMPONENT_VTABLE_RVAS:
            self.pack(self.ui_component + offset, '<Q', self.module_base + vtable)
        self.pack(self.ui_component + 0x150, '<Q', self.ui_manager)
        self.ui_group = self.ui_manager + 0x5b0
        sentinel = self.ui_group + 0x28
        self.pack(self.ui_group, '<7Q', self.module_base + BUTTON_GROUP_VTABLE_RVA,
                  1, 2, 4, 8, node, node)
        self.pack(self.ui_group + 0x3c, '<I', 1)
        self.pack(node, '<3Q', sentinel, sentinel, self.resource)

    def add_selectable(self, values=(True, False)):
        self.selectable_values = []
        name = self.string('selectable')
        self.pack(name + 0x1c, '<I', 0x405bc1e7)
        for row, available in zip(self.dialog_rows, values, strict=True):
            s = int(row['as3'], 0)
            obj, traits, table = self.alloc(0x38), self.alloc(0x98), self.alloc(0x300)
            end = table + 0x48
            keys = (end + 6 * 8 + 15) & ~15
            value_array = (keys + 6 * 16 + 31) & ~31
            buckets = (value_array + 6 * 32 + 15) & ~15
            self.pack(s + 0xc0, '<Q', name)
            self.pack(s + 0xe0, '<4Q', 0xc, 0, obj, 0)
            self.pack(obj, '<Q', self.module_base + 0x04ea6dd0)
            self.pack(obj + 0x28, '<QQ', traits, table)
            self.pack(traits, '<Q', self.module_base + 0x04ea6e90)
            self.pack(traits + 0x88, '<B', 2)
            self.pack(table, '<QIIQQQQQQ', 0x5000, 1, 1, end, 6, keys, value_array, 7, buckets)
            self.pack(table + 0x40, '<Q', 1)
            self.pack(keys, '<QQ', 0, name)
            for index in range(8):
                self.pack(buckets + 16 * index, '<qq', -1, -1)
            self.pack(buckets + 16 * 7, '<qq', 0, -1)
            self.pack(value_array, '<4Q', 1, 0, 0xfedcba9876543200 | int(available), 0x987654)
            self.selectable_values.append(value_array)


class DialogProbeTests(unittest.TestCase):
    def assert_unknown(self, result):
        self.assertFalse(result['complete'], result.get('error'))
        self.assertIsNone(result['focused_candidate'])
        self.assertFalse(result['product_eligible'])
        self.assertEqual(result['focus_state'], 'unknown')

    def test_current_owner_title_body_buttons_and_handler_join(self):
        m = DialogMemory()
        r = m.capture_dialog()
        self.assertTrue(r['complete'], r.get('error'))
        self.assertEqual(r['title']['text'], 'Fixture confirmation')
        self.assertEqual(r['body']['text'], 'An independent invented description.')
        self.assertEqual([row['label'] for row in r['controls']], ['Confirm0', 'Back0'])
        self.assertEqual(r['focused_candidate']['label'], 'Confirm0')
        self.assertEqual(r['focus_handler']['focused_item_offset'], '0x118')
        self.assertFalse(r['product_eligible'])
        self.assertFalse(r['active_view_verified'])
        self.assertFalse(r['modal_order_verified'])
        self.assertIsNone(r['generation'])

    def test_focus_changes_while_legacy_list_current_stays_zero(self):
        m = DialogMemory()
        for index, label in [(0, 'Confirm0'), (1, 'Back0'), (0, 'Confirm0')]:
            m.set_dialog_focus(index)
            r = m.capture_dialog()
            self.assertTrue(r['complete'], r.get('error'))
            self.assertEqual(r['focused_candidate']['label'], label)
            self.assertEqual(struct.unpack_from('<i', m.data, int(m.list_info['as3'], 0) + 0x270)[0], 0)

    def test_generic_data_field_below_display_header_is_not_rejected(self):
        m = DialogMemory(focus_offset=0x60)
        m.set_dialog_focus(1)
        r = m.capture_dialog()
        self.assertTrue(r['complete'], r.get('error'))
        self.assertEqual(r['focused_candidate']['label'], 'Back0')
        self.assertEqual(r['focus_handler']['focused_item_offset'], '0x60')

    def test_initial_null_is_unknown_without_default_index_fallback(self):
        m = DialogMemory()
        m.set_dialog_focus(None)
        r = m.capture_dialog()
        self.assertTrue(r['complete'], r.get('error'))
        self.assertIsNone(r['focused_candidate'])
        self.assertEqual(r['focus_state'], 'unknown_null_handler_item')
        self.assertEqual(len(r['controls']), 2)

    def test_reused_addresses_and_reordered_display_use_current_labels(self):
        m = DialogMemory()
        first = m.capture_dialog()
        self.assertEqual(first['focused_candidate']['label'], 'Confirm0')
        m.set_text(m.dialog_labels[0], 'Back now')
        m.set_text(m.dialog_labels[1], 'Confirm now')
        m.set_children(m.inner_list_d, [int(row['display'], 0) for row in reversed(m.dialog_rows)])
        r = m.capture_dialog()
        self.assertTrue(r['complete'], r.get('error'))
        self.assertEqual(r['focused_candidate']['label'], 'Back now')
        self.assertIsNone(r['focused_candidate']['index_zero_based'])
        self.assertFalse(r['renderer_vector']['screen_navigation_order_verified'])

    def test_dynamic_renderer_count(self):
        for count in (1, 3, 5):
            m = DialogMemory(count)
            r = m.capture_dialog()
            self.assertTrue(r['complete'], r.get('error'))
            self.assertEqual(len(r['controls']), count)

    def test_root_and_box_membership_required_not_only_backlinks(self):
        for parent in ('root', 'box_d'):
            m = DialogMemory()
            m.set_children(getattr(m, parent), [])
            self.assert_unknown(m.capture_dialog())

    def test_hidden_root_list_or_label_rejected(self):
        for selected in ('root', 'box_d', 'list_d', 'inner_list_d', 'label'):
            m = DialogMemory()
            d = m.dialog_labels[0] if selected == 'label' else getattr(m, selected)
            m.pack(d + 0x6a, '<H', 0)
            self.assert_unknown(m.capture_dialog())

    def test_invalid_native_owner_handle_and_resource_rejected(self):
        for where, value in [('owner', 0), ('aux', 0), ('wrapper', 0), ('handle', 0), ('handle_aux', 0), ('resource', 0)]:
            m = DialogMemory()
            address = {'owner': m.owner, 'aux': m.owner + 0x20, 'wrapper': m.owner + 0x88,
                'handle': m.dialog_handle, 'handle_aux': m.dialog_handle + 16, 'resource': m.dialog_handle + 8}[where]
            m.pack(address, '<Q', value)
            self.assert_unknown(m.capture_dialog())

    def test_closed_or_closing_root_rejected(self):
        for opened, closing in [(0, 0), (1, 1)]:
            m = DialogMemory()
            m.pack(int(m.app['as3'], 0) + 0x1b0, '<2B', opened, closing)
            self.assert_unknown(m.capture_dialog())

    def test_handler_wrong_class_type_or_weak_reference_rejected(self):
        for mode in ('class', 'vptr', 'tagged', 'absent'):
            m = DialogMemory()
            if mode == 'class':
                m.pack(m.handler + 0x28, '<Q', m.make_traits('fixture::UnrelatedHandler', [('_focusedItem', 3, 0x118)]))
            elif mode == 'vptr':
                m.pack(m.handler, '<Q', m.module_base + VT['container'])
            else:
                m.pack(int(m.list_info['as3'], 0) + 0x258, '<Q', m.handler | 1 if mode == 'tagged' else 0)
            self.assert_unknown(m.capture_dialog())

    def test_focused_item_outside_current_list_or_tagged_rejected(self):
        for mode in ('outside', 'tagged'):
            m = DialogMemory()
            if mode == 'outside':
                other = m.attach(m.node(), m.button_t)
                m.pack(m.handler + 0x118, '<Q', int(other['as3'], 0))
            else:
                m.pack(m.handler + 0x118, '<Q', int(m.dialog_rows[0]['as3'], 0) | 1)
            self.assert_unknown(m.capture_dialog())

    def test_vector_wrong_type_weak_duplicate_and_count_rejected(self):
        for mode in ('type', 'storage', 'weak', 'duplicate', 'count', 'high_count'):
            m = DialogMemory()
            if mode in ('type', 'storage'):
                m.pack(m.vector + (0 if mode == 'type' else 0x40), '<Q', 0)
            elif mode == 'weak':
                m.pack(m.vector_data, '<I', 0x20c)
            elif mode == 'duplicate':
                m.pack(m.vector_data + 48, '<Q', int(m.dialog_rows[0]['as3'], 0))
            else:
                m.pack(m.vector + 0x60, '<Q', 0 if mode == 'count' else 2**32 + 2)
            self.assert_unknown(m.capture_dialog())

    def test_current_focus_change_during_packet_discards_candidate(self):
        m = DialogMemory()
        def change(address, size, count):
            if address == m.handler + 0x118 and count == 2:
                m.set_dialog_focus(1)
        m.on_read = change
        self.assert_unknown(m.capture_dialog())

    def test_native_end_failure_discards_candidate(self):
        m = DialogMemory()
        m.end_failure = True
        self.assert_unknown(m.capture_dialog())

    def test_identity_build_failure_does_not_read(self):
        for mode in ('identity', 'build'):
            m = DialogMemory()
            game = dict(m.game)
            if mode == 'identity':
                game['creation'] += 1
            else:
                m.build_id = 'bad'
            r = probe_dialog(m, owner=m.owner, game=game, session_id='fixture')
            self.assert_unknown(r)
            self.assertEqual(m.requests, [])

    def test_title_subtree_ambiguous_rejected(self):
        m = DialogMemory()
        second = m.node(kind='text')
        m.set_text(second, 'Extra hidden assumption')
        m.set_children(m.title_wrapper, [m.title_leaf, second])
        self.assert_unknown(m.capture_dialog())

    def test_optional_current_timeline_does_not_guess_null_handler_focus(self):
        m = DialogMemory()
        m.add_timelines()
        m.set_dialog_focus(None)
        r = m.capture_dialog(include_timeline=True)
        self.assertTrue(r['complete'], r.get('error'))
        self.assertTrue(r['timeline_collected'])
        self.assertEqual([c['timeline']['current_label'] for c in r['controls']], ['focus', 'idle'])
        self.assertTrue(all(c['timeline']['current_frame_label'] is None for c in r['controls']))
        self.assertIsNone(r['focused_candidate'])
        self.assertEqual(r['focus_state'], 'unknown_null_handler_item')
        self.assertFalse(r['product_eligible'])

    def test_timeline_type_failure_discards_entire_current_packet(self):
        m = DialogMemory()
        definition, _ = m.add_timelines()
        m.pack(definition, '<Q', 0)
        r = m.capture_dialog(include_timeline=True)
        self.assert_unknown(r)
        self.assertFalse(r['timeline_collected'])
        self.assertNotIn('controls', r)

    def test_timeline_frame_change_during_recheck_discards_packet(self):
        m = DialogMemory()
        m.add_timelines()
        frame_start = int(m.dialog_rows[0]['display'], 0) + 0x110
        def change(address, size, count):
            if address == frame_start and count == 2:
                m.pack(frame_start + 12, '<I', 9)
        m.on_read = change
        r = m.capture_dialog(include_timeline=True)
        self.assert_unknown(r)
        self.assertNotIn('controls', r)

    def test_late_coordinator_failure_removes_nested_current_timeline(self):
        m = DialogMemory()
        m.add_timelines()
        m.digest = 'fixture-only'
        state = dict(game=m.game, runner=m.game, session_id='fixture',
                     launch_token='one', build_id=BUILD_ID)
        changed = {**state, 'launch_token': 'two'}
        with tempfile.TemporaryDirectory() as directory, \
                patch('native.dialog_menu_probe.require_current_state', side_effect=[
                    (state, None, {}), (state, None, {}), (changed, None, {})]), \
                patch('native.dialog_menu_probe.BatchWatchSession') as factory, patch('builtins.print'):
            factory.return_value.__enter__.return_value = m
            target = Path(directory) / 'output'
            code = main(['--state', 'fixture-state', '--owner', hex(m.owner),
                         '--collector', 'fixture-collector', '--timeline', '--output', str(target)])
            r = json.loads((target / 'summary.json').read_text(encoding='utf-8'))
        self.assertEqual(code, 2)
        self.assertIn('packet_end', r)
        self.assertEqual(r['error']['message'], 'coordinator_changed_during_dialog_probe')
        self.assert_unknown(r)
        self.assertNotIn('controls', r)
        self.assertNotIn('focus_handler', r)
        self.assertFalse(r['timeline_collected'])

    def test_verified_behavior_resolves_initial_focus_and_preserves_handler_null(self):
        m = DialogMemory()
        m.add_timelines()
        m.set_dialog_focus(None)
        with patch('native.dialog_menu_probe.read_dialog_focus_behavior', side_effect=current_behavior_stub) as behavior:
            r = m.capture_dialog(include_focus_behavior=True)
        self.assertTrue(r['complete'], r.get('error'))
        self.assertEqual(r['focused_candidate']['label'], 'Confirm0')
        self.assertEqual(r['focus_source'], 'verified_timeline')
        self.assertEqual(r['focus_handler']['focused_item'], '0x0')
        self.assertTrue(r['timeline_collected'])
        self.assertEqual(behavior.call_count, 1)  # Both current objects share Traits.
        self.assertFalse(r['product_eligible'])
        self.assertIsNone(r['focused_candidate']['activation_available'])

    def test_current_handler_and_behavior_must_agree_after_navigation(self):
        m = DialogMemory()
        m.add_timelines((9, 14))
        m.set_dialog_focus(1)
        with patch('native.dialog_menu_probe.read_dialog_focus_behavior', side_effect=current_behavior_stub):
            r = m.capture_dialog(include_focus_behavior=True)
        self.assertTrue(r['complete'], r.get('error'))
        self.assertEqual(r['focused_candidate']['label'], 'Back0')
        self.assertEqual(r['focus_source'], 'handler_and_verified_timeline')
        m.set_dialog_focus(0)
        with patch('native.dialog_menu_probe.read_dialog_focus_behavior', side_effect=current_behavior_stub):
            r = m.capture_dialog(include_focus_behavior=True)
        self.assert_unknown(r)
        self.assertEqual(r['error']['message'], 'dialog_handler_and_timeline_focus_disagree')
        self.assertNotIn('controls', r)

    def test_multiple_or_absent_timeline_focus_does_not_choose_a_default(self):
        for frames in ((14, 14), (9, 9)):
            m = DialogMemory()
            m.add_timelines(frames)
            m.set_dialog_focus(None)
            with patch('native.dialog_menu_probe.read_dialog_focus_behavior', side_effect=current_behavior_stub):
                r = m.capture_dialog(include_focus_behavior=True)
            self.assertTrue(r['complete'], r.get('error'))
            self.assertIsNone(r['focused_candidate'])
            self.assertEqual(r['focus_state'], 'unknown_nonunique_timeline_focus')

    def test_select_and_unknown_animation_states_do_not_imply_focus(self):
        proof = current_behavior_stub(lambda *args: struct.pack('<Q', 1),
            build_id=BUILD_ID, module_base=0, as3=0, as3_owner_slot=0, expected_display=1)
        for state in ('select', 'focusExtra', None):
            controls = [{'as3': '0x1', 'traits': 't', 'timeline': {'current_label': 'focus'}},
                        {'as3': '0x2', 'traits': 't', 'timeline': {'current_label': state}}]
            current, result, source = join_timeline_focus(controls, controls[0], {'t': proof})
            self.assertIsNone(current)
            self.assertEqual(result, 'unknown_timeline_transition')
            self.assertEqual(source, 'unknown')

    def test_behavior_failure_and_late_native_failure_do_not_leak_proofs(self):
        for mode in ('behavior', 'end'):
            m = DialogMemory()
            m.add_timelines()
            m.end_failure = mode == 'end'
            effect = ValueError('fixture_code_changed') if mode == 'behavior' else current_behavior_stub
            with patch('native.dialog_menu_probe.read_dialog_focus_behavior', side_effect=effect):
                r = m.capture_dialog(include_focus_behavior=True)
            self.assert_unknown(r)
            self.assertNotIn('focus_behaviors', r)
            self.assertNotIn('controls', r)

    def test_button_ownership_uses_current_wrapper_without_promoting_product(self):
        m = DialogMemory()
        m.add_button_ownership()
        r = m.capture_dialog(include_button_ownership=True)
        self.assertTrue(r['complete'], r.get('error'))
        o = r['button_ownership']
        self.assertTrue(o['supplied_wrapper_interface_matches'])
        self.assertTrue(o['current_resource']['in_button_list'])
        self.assertTrue(o['current_resource']['target_mask_set'])
        self.assertTrue(o['current_resource']['passes_resource_dispatch_gate'])
        self.assertEqual(len(o['resources']), 1)
        self.assertFalse(r['active_view_verified'])
        self.assertFalse(r['product_eligible'])
        self.assertIsNone(o['actual_event_delivery'])
        self.assertIsNone(r['focused_candidate']['activation_available'])

    def test_button_mask_gate_and_dirty_state_remain_distinct(self):
        for mode in ('mask', 'gate', 'dirty'):
            m = DialogMemory()
            m.add_button_ownership()
            if mode == 'mask':
                m.pack(m.resource + 0xe0, '<Q', 0)
                m.pack(m.ui_group + 0x3c, '<I', 0)
            elif mode == 'gate':
                m.pack(m.resource + 0x47c, '<B', 1)
            else:
                m.pack(m.ui_group + 0x38, '<B', 1)
            r = m.capture_dialog(include_button_ownership=True)
            self.assertTrue(r['complete'], r.get('error'))
            o = r['button_ownership']
            self.assertEqual(o['current_resource']['target_mask_set'], mode != 'mask')
            self.assertEqual(o['current_resource']['passes_resource_dispatch_gate'], mode != 'gate')
            self.assertEqual(o['group']['settled'], mode != 'dirty')
            self.assertFalse(r['active_view_verified'])

    def test_wrong_wrapper_interface_and_late_end_remove_ownership(self):
        for mode in ('wrapper', 'end'):
            m = DialogMemory()
            m.add_button_ownership()
            if mode == 'wrapper':
                m.pack(m.owner + 0x98, '<Q', m.ui_component + 0x60)
            else:
                m.end_failure = True
            r = m.capture_dialog(include_button_ownership=True)
            self.assert_unknown(r)
            self.assertNotIn('button_ownership', r)

    def test_button_gate_change_at_recheck_discards_whole_dialog(self):
        m = DialogMemory()
        m.add_button_ownership()
        def change(address, size, count):
            if address == m.resource + 0x478 and count == 2:
                m.pack(address, '<B', 0)
        m.on_read = change
        r = m.capture_dialog(include_button_ownership=True)
        self.assert_unknown(r)
        self.assertNotIn('button_ownership', r)
        self.assertNotIn('controls', r)

    def test_late_coordinator_failure_discards_button_ownership(self):
        m = DialogMemory()
        m.add_button_ownership()
        m.digest = 'fixture-only'
        state = dict(game=m.game, runner=m.game, session_id='fixture', launch_token='one', build_id=BUILD_ID)
        changed = {**state, 'launch_token': 'two'}
        with tempfile.TemporaryDirectory() as directory, \
                patch('native.dialog_menu_probe.require_current_state', side_effect=[
                    (state, None, {}), (state, None, {}), (changed, None, {})]), \
                patch('native.dialog_menu_probe.BatchWatchSession') as factory, patch('builtins.print'):
            factory.return_value.__enter__.return_value = m
            target = Path(directory) / 'output'
            code = main(['--state', 'fixture-state', '--owner', hex(m.owner),
                         '--collector', 'fixture-collector', '--button-ownership', '--output', str(target)])
            r = json.loads((target / 'summary.json').read_text(encoding='utf-8'))
        self.assertEqual(code, 2)
        self.assertIn('packet_end', r)
        self.assert_unknown(r)
        self.assertNotIn('button_ownership', r)

    def test_selectable_reads_current_data_boolean_without_activation_inference(self):
        m = DialogMemory()
        m.add_timelines()
        m.add_selectable()
        m.set_dialog_focus(None)
        with patch('native.dialog_menu_probe.read_dialog_focus_behavior', side_effect=current_behavior_stub):
            r = m.capture_dialog(include_selectable=True)
        self.assertTrue(r['complete'], r.get('error'))
        self.assertTrue(r['focus_behavior_requested'])
        self.assertTrue(r['timeline_requested'])
        self.assertEqual([c['own_dynamic_selectable_value'] for c in r['controls']], [True, False])
        self.assertTrue(all(c['method_property_resolution_verified'] is False for c in r['controls']))
        self.assertTrue(all(c['method_predicate_result'] is None for c in r['controls']))
        self.assertTrue(all('selectable_condition' not in c for c in r['controls']))
        self.assertTrue(all(c['activation_available'] is None for c in r['controls']))
        self.assertEqual(r['focused_candidate']['label'], 'Confirm0')
        self.assertFalse(r['product_eligible'])

    def test_nonboolean_selectable_does_not_become_false(self):
        m = DialogMemory()
        m.add_timelines()
        m.add_selectable()
        m.pack(m.selectable_values[0], '<I', 2)
        with patch('native.dialog_menu_probe.read_dialog_focus_behavior', side_effect=current_behavior_stub):
            r = m.capture_dialog(include_selectable=True)
        self.assertTrue(r['complete'], r.get('error'))
        self.assertIsNone(r['controls'][0]['own_dynamic_selectable_value'])
        self.assertEqual(r['controls'][0]['selectable_evidence']['value_kind'], 2)

    def test_weak_or_wrong_data_value_rejects_current_packet(self):
        for flags in (0x20c, 0xa):
            m = DialogMemory()
            m.add_timelines()
            m.add_selectable()
            m.pack(int(m.dialog_rows[0]['as3'], 0) + 0xe0, '<I', flags)
            with patch('native.dialog_menu_probe.read_dialog_focus_behavior', side_effect=current_behavior_stub):
                r = m.capture_dialog(include_selectable=True)
            self.assert_unknown(r)
            self.assertEqual(r['error']['message'], 'dialog_data_not_strong_object')
            self.assertNotIn('controls', r)

    def test_dynamic_value_change_at_uncached_recheck_discards_packet(self):
        m = DialogMemory()
        m.add_timelines()
        m.add_selectable()
        def change(address, size, count):
            if address == m.selectable_values[0] and count == 2:
                m.pack(address + 16, '<B', 0)
        m.on_read = change
        with patch('native.dialog_menu_probe.read_dialog_focus_behavior', side_effect=current_behavior_stub):
            r = m.capture_dialog(include_selectable=True)
        self.assert_unknown(r)
        self.assertNotIn('controls', r)
        self.assertNotIn('focus_behaviors', r)

    def test_dynamic_observation_does_not_survive_failed_native_end(self):
        m = DialogMemory()
        m.add_timelines()
        m.add_selectable()
        m.end_failure = True
        with patch('native.dialog_menu_probe.read_dialog_focus_behavior', side_effect=current_behavior_stub):
            r = m.capture_dialog(include_selectable=True)
        self.assert_unknown(r)
        self.assertNotIn('controls', r)
        self.assertNotIn('focus_behaviors', r)


if __name__ == '__main__':
    unittest.main()
