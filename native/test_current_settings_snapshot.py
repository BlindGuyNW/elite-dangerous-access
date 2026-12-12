"""Invented packet evidence for the closed and open Presets adapter."""

from copy import deepcopy
from dataclasses import replace
import struct
import unittest

from elite_access.observation_context import FenceRejected
from native.current_menu_content import _Project
from native.current_menu_probe import Limits, VT, number
from native.current_read_fence import CurrentReadFence
from native.current_settings_snapshot import (
    FOCUS_SCOPE, LIST_SCOPE, RESULT_KIND, compile_settings_snapshot, read_current_settings_snapshot,
)
from native.help_menu_probe import TEXT_BRIDGE_VTABLE, TEXT_INSTANCE_VTABLE
from native.module_watch import ModuleWatchReads
from native.test_current_menu_content import BASE, CONTEXT, Fixture
from native.test_current_read_fence import Session


class _Session(Session):
    def __init__(self, report):
        super().__init__()
        self.game = report['game']
        self.module_base = BASE
        self.command_id = report['packet_end']['command_id']
        self.identity = {key: report['packet_start'][key] for key in (
            'pid', 'creation_filetime', 'build_id', 'atomic_snapshot', 'product_eligible')}
        self.patch_end = {}

    def begin(self, count, ms):
        record = super().begin(count, ms)
        return {**self.identity, **record, 'command_id': self.command_id,
                'mapping_validation': 'packet_observed_pages_ranges_end_pending_v3'}

    def end(self):
        record = super().end()
        packet = record['packet_id']
        return {**self.identity, **record, 'command_id': self.command_id,
                'commands': self.command_id - packet - 1, 'first_command_id': packet + 1,
                'last_command_id': self.command_id - 1, 'identity_and_file_verified_at_end': True,
                'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3',
                'anchor_validation': 'per_request_and_end', **self.patch_end}


class _SettingsFixture:
    def __init__(self, scope):
        fixture = Fixture(scope, 'frontend.components::ComboBoxItemRenderer')
        self.report = fixture.report
        self.session = _Session(fixture.report)
        self.io = ModuleWatchReads(self.session, Limits())
        self.io.count = self.report['request_count']
        self.io.module_packet_id = self.report['packet_start']['packet_id']
        self.menu = fixture.details['menu']
        focus = fixture.details['focus_input_scope']['current_fields']['_currentFocus']
        focus['span'] = 4096
        fixture.details['input_route_gate']['current_scope_fields']['_currentFocus']['span'] = 4096
        focus_key = (number(focus['address']), 8, number(focus['owner_slot']), number(focus['owner']), 4096)
        self.io.saved[focus_key] = bytes.fromhex(focus['raw_hex'])
        self.focus_key = focus_key

        if scope == FOCUS_SCOPE:
            summary = self.menu['focused_summary']
            summary.update(label='Presets\r', value='Keyboard & Mouse')
            field, vector = summary['fields']['_isFocused'], summary['logical_renderer_vector']
        else:
            self.menu['label'] = 'Presets\r'
            shown = self.menu['displayed_value_source']
            fixture.late(self.menu, 'displayed_value', 'Keyboard & Mouse', shown)
            field = self.menu['focused_option']['fields']['_isFocused']
            vector = self.menu['logical_renderer_vector']
            self.menu['options'][1]['fields']['_isFocused']['offset'] = '0x40'
        field['offset'] = '0x40'

        project = _Project(self.report, CONTEXT, BASE)
        self.prepared = project.project()
        control = project.binding['control']
        self.local_focus_key = (control['as3'] + 0x40, 1, control['owner_slot'], control['as3'], 0x41)
        self.io.saved[self.local_focus_key] = b'\1'
        pointer, slot, data = (number(vector[name]) for name in ('address', 'owner_slot', 'data'))
        count = vector['count']
        self.io.saved[pointer + 0x58, 16, slot, pointer, 0x78] = struct.pack('<2Q', data, count)
        vector_body = b''.join(struct.pack('<I12xQ8x', 0xc, number(row['as3'])) for row in vector['elements'])
        self.vector_key = (data, count * 32, pointer + 0x58, data, count * 32)
        self.io.saved[self.vector_key] = vector_body
        self.label_key = self._add_text(project.binding['label_source'], self.prepared.content.label)
        if scope == FOCUS_SCOPE:
            self.value_key = self._add_text(project.binding['value_source'], self.prepared.content.value)
        else:
            self._add_text(project.binding['caption_source'], self.menu['label'])
            self.value_key = self._add_text(project.binding['displayed_value_source'], self.prepared.displayed_value)
        self.session.heap = deepcopy(self.io.saved)
        self.fence = CurrentReadFence(self.io, self.report)

    def _add_text(self, binding, value):
        item, saved = binding['text'], self.io.saved
        instance, display, slot = (item[k] for k in ('as3', 'display', 'owner_slot'))
        for offset, raw in ((0, BASE + TEXT_INSTANCE_VTABLE), (0x28, item['traits']), (0x88, display)):
            saved[instance + offset, 8, slot, instance, 0x90] = struct.pack('<Q', raw)
        display_slot = instance + 0x88
        view, doc, array, paragraph, buffer = (display + i * 0x10000 for i in range(1, 6))
        saved[display, 8, display_slot, display, 0xe8] = struct.pack('<Q', BASE + VT['text'])
        saved[display + 0x38, 8, display_slot, display, 0xe8] = bytes(8)
        saved[display + 0x6a, 4, display_slot, display, 0xe8] = b'\0\x40\0\x10'
        saved[display + 0x40, 32, display_slot, display, 0x500] = struct.pack(
            '<4Q', BASE + TEXT_BRIDGE_VTABLE, 0, instance, display)
        text = value.encode('utf-16-le')
        saved[display + 0xe0, 8, display_slot, display, 0xe8] = struct.pack('<Q', view)
        saved[view + 0x10, 8, display + 0xe0, view, 0x18] = struct.pack('<Q', doc)
        saved[doc + 0x18, 16, view + 0x10, doc, 0x28] = struct.pack('<2Q', array, 1)
        saved[array, 8, doc + 0x18, array, 8] = struct.pack('<Q', paragraph)
        saved[paragraph, 16, array, paragraph, 16] = struct.pack('<2Q', buffer, len(text) // 2)
        key = (buffer, len(text), paragraph, buffer, len(text))
        saved[key] = text
        return key

    def compile(self, prepared=None):
        return compile_settings_snapshot(self.io, self.report, self.fence, prepared or self.prepared, CONTEXT)


class SettingsSnapshotTests(unittest.TestCase):
    def test_closed_and_open_require_an_original_fresh_native_packet(self):
        for scope in (FOCUS_SCOPE, LIST_SCOPE):
            with self.subTest(scope=scope):
                fixture = _SettingsFixture(scope)
                session, events, guards = fixture.session, [], []
                program = fixture.compile()
                self.assertIsNotNone(program)
                self.assertFalse(session.calls)
                current, evidence = read_current_settings_snapshot(program, session, emit=events.append,
                    guard=lambda: guards.append((session.packet_id, len(session.calls))))
                self.assertIs(current, fixture.prepared)
                self.assertEqual(guards, [(None, 0), (None, len(session.calls))])
                self.assertEqual(evidence['kind'], RESULT_KIND)
                self.assertTrue(evidence['complete'])
                self.assertEqual(evidence['packet_end']['commands'], evidence['request_count'])
                self.assertEqual(len([event for event in events if event['event'] == 'completed']),
                                 evidence['request_count'])

    def test_cold_values_and_fence_coverage_must_agree(self):
        fixture = _SettingsFixture(FOCUS_SCOPE)
        changed = replace(fixture.prepared, content=replace(fixture.prepared.content, value='Different'))
        self.assertIsNone(fixture.compile(changed))
        fixture.io.saved[fixture.label_key] = bytes(fixture.label_key[1])
        self.assertIsNone(fixture.compile())
        self.assertFalse(fixture.session.calls)

    def test_changes_in_selected_proof_fail_closed(self):
        for which in ('focus_key', 'local_focus_key', 'vector_key', 'label_key', 'value_key'):
            with self.subTest(which=which):
                fixture = _SettingsFixture(LIST_SCOPE)
                program = fixture.compile()
                key = getattr(fixture, which)
                fixture.session.heap[key] = bytes(key[1])
                with self.assertRaisesRegex(ValueError, 'dependency_bytes_changed'):
                    read_current_settings_snapshot(program, fixture.session, emit=lambda _: None, guard=lambda: None)
                self.assertTrue(fixture.fence.retired)

    def test_incomplete_end_cannot_publish(self):
        fixture = _SettingsFixture(FOCUS_SCOPE)
        program = fixture.compile()
        fixture.session.patch_end['anchor_validation'] = 'unverified'
        with self.assertRaisesRegex(ValueError, 'native_packet_unverified'):
            read_current_settings_snapshot(program, fixture.session, emit=lambda _: None, guard=lambda: None)
        self.assertTrue(fixture.fence.retired)

    def test_superseding_input_before_packet_does_not_read(self):
        fixture = _SettingsFixture(FOCUS_SCOPE)
        program = fixture.compile()

        def guard():
            raise FenceRejected('input_changed_before_packet')

        with self.assertRaises(FenceRejected):
            read_current_settings_snapshot(program, fixture.session, emit=lambda _: None, guard=guard)
        self.assertFalse(fixture.session.calls)
        self.assertFalse(fixture.fence.retired)

    def test_superseding_input_during_packet_cannot_publish(self):
        fixture = _SettingsFixture(FOCUS_SCOPE)
        program = fixture.compile()
        current_epoch = 0

        def input_arrives():
            nonlocal current_epoch
            current_epoch += 1

        def guard():
            if current_epoch:
                raise FenceRejected('input_changed_before_packet')

        fixture.session.after_read = input_arrives
        with self.assertRaises(FenceRejected):
            read_current_settings_snapshot(program, fixture.session, emit=lambda _: None, guard=guard)
        self.assertGreater(current_epoch, 0)
        self.assertEqual(fixture.session.calls[-1], ('end',))
        self.assertFalse(fixture.fence.retired)
        self.assertIsNone(fixture.session.packet_id)


if __name__ == '__main__':
    unittest.main()
