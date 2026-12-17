"""Current-menu byte fixtures plus the new protocol on an owned helper process."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import native.current_menu_probe as probe_module
from native.current_menu_probe import BUILD_ID, HEAD_FIELDS, HINT_NAMES, Limits, ProbeSession, VT, name_hints, probe, require_current_state
from elite_access.native_client import NativeReadError


class MemoryFixture:
    """Invented structure with deliberately different indices and field offsets."""

    module_base = 0x140000000

    def __init__(self, labels=('Start', 'Options', 'Exit')):
        self.data = bytearray(0x200000)
        self.cursor, self.command_id = 0x10000, 0
        self.requests, self.counts, self.on_read = [], {}, None
        self.activity = self.alloc(0x200)
        self.wrapper, self.handle = self.alloc(0x30), self.alloc(0x18)
        self.resource, self.holder = self.alloc(0x3b0), self.alloc(0x20)
        self.movie, self.script_root, self.stage = self.alloc(0x20), self.alloc(0x1a0), self.alloc(0x118)
        for kind in ('activity', 'wrapper', 'handle', 'resource', 'holder', 'movie', 'script_root'):
            self.pack(getattr(self, kind), '<Q', self.module_base + VT[kind])
        self.pack(self.activity + 0x70, '<Q', self.wrapper)
        self.pack(self.activity + 0x79, '<B', 1)
        self.pack(self.activity + 0x80, '<Q', self.module_base + VT['activity_80'])
        self.pack(self.activity + 0xa8, '<Q', self.module_base + VT['activity_a8'])
        self.pack(self.activity + 0x190, '<Q', self.handle)
        self.pack(self.wrapper + 0x28, '<Q', self.resource)
        self.pack(self.handle + 8, '<Q', self.resource)
        self.pack(self.resource + 0x3a8, '<Q', self.holder)
        self.pack(self.holder + 0x18, '<Q', self.movie)
        self.pack(self.movie + 0x18, '<Q', self.script_root)
        self.pack(self.script_root + 0x10, '<Q', self.movie)
        self.pack(self.script_root + 0x198, '<Q', self.stage)
        self.pack(self.stage, '<Q', self.module_base + 0x123450)
        self.root = self.node('rootFresh')
        self.pack(self.root + 0x38, '<Q', self.stage)
        self.pack(self.stage + 0x110, '<Q', self.root)
        self.popup, outer, self.view = self.node('popupContainer', visible=False), self.node(), self.node('viewContainer')
        heading, empty, shell = self.node('contentHeading'), self.node('decoration'), self.node()
        self.navigation, middle, self.row_list = self.node('navigation'), self.node(), self.node()
        self.set_children(self.root, [self.popup, outer])
        self.set_children(outer, [heading, self.view])
        self.set_children(self.view, [empty, shell])
        self.set_children(shell, [self.navigation])
        self.set_children(self.navigation, [middle])
        self.set_children(middle, [self.row_list])
        self.traits = self.alloc(0x100)
        namespace = self.alloc(0x40)
        self.pack(self.traits, '<Q', self.module_base + 0x04eaa590)
        self.pack(self.traits + 0xd8, '<2Q', namespace, self.string('FixtureControl'))
        self.pack(namespace + 0x38, '<Q', self.string('fixture'))
        ancestor, rows = self.alloc(32), self.alloc(4 * 64)
        self.pack(self.traits + 0x28, '<4Q', 4, ancestor, 0, 0)
        self.pack(ancestor, '<4Q', 0, 0, rows, 4)
        self.offsets = {'_isFocused': 0x234, '_enabled': 0x235, '_selectable': 0x236, '_disabledState': 0x238}
        for index, (name, offset) in enumerate(self.offsets.items()):
            self.pack(rows + index * 64, '<QqIi', self.string(name), -1, (6 if name == '_disabledState' else 5) << 6, offset)
        self.controls, self.instances, self.text_buffers, self.sub_labels = [], [], [], []
        for index, text in enumerate(labels):
            row, instance, content = self.node(), self.node(f'instance{901 + index}'), self.node()
            primary, secondary = self.node('labelFieldContainer'), self.node('subLabelFieldContainer', visible=False)
            label = self.node('labelField', kind='text')
            sub_label = self.node('labelField', kind='text')
            self.text_buffers.append(self.set_text(label, text))
            self.set_text(sub_label, 'labelField\r\r')
            self.set_children(row, [self.node('decoration'), instance])
            self.set_children(instance, [content])
            self.set_children(content, [secondary, primary])
            self.set_children(primary, [label])
            self.set_children(secondary, [sub_label])
            as3 = self.alloc(0x300)
            self.pack(row + 0x6d, '<B', 0x50)
            self.pack(row + 0x140, '<4Q', self.module_base + VT['movieclip_bridge'], as3, 0, row)
            self.pack(as3, '<Q', self.module_base + 0x04ec3fe0)
            self.pack(as3 + 0x28, '<Q', self.traits)
            self.pack(as3 + 0x88, '<Q', row)
            self.pack(as3 + 0x234, '<3B', int(index == 1), 1, int(index != 0))
            self.pack(as3 + 0x238, '<i', 0)
            self.controls.append(row)
            self.instances.append(as3)
            self.sub_labels.append(sub_label)
        self.set_children(self.row_list, self.controls)

    def alloc(self, size):
        address = self.cursor
        self.cursor += (size + 15) & ~15
        assert self.cursor < len(self.data)
        return address

    def pack(self, address, fmt, *values):
        struct.pack_into(fmt, self.data, address, *values)

    def string(self, text):
        encoded = text.encode('utf-8')
        node, buffer = self.alloc(40), self.alloc(max(len(encoded), 1))
        self.pack(node, '<Q', buffer)
        self.pack(node + 32, '<I', len(encoded))
        self.data[buffer:buffer + len(encoded)] = encoded
        return node

    def node(self, name=None, kind='container', visible=True):
        address = self.alloc(0x500)
        self.pack(address, '<Q', self.module_base + VT[kind])
        self.pack(address + 0x6a, '<H', 0x4000 if visible else 0)
        if name is not None:
            extra = self.alloc(0x18)
            self.pack(address + 0x70, '<Q', extra)
            self.pack(extra + 0x10, '<Q', self.string(name))
        return address

    def set_children(self, parent, children):
        array = self.alloc(max(16 * len(children), 1))
        self.pack(parent + 0xd8, '<2Q', array, len(children))
        for index, child in enumerate(children):
            self.pack(array + 16 * index, '<Q', child)
            self.pack(child + 0x38, '<Q', parent)

    def set_text(self, display, text):
        encoded = (text + '\0').encode('utf-16-le')
        view, doc, array, paragraph, buffer = (self.alloc(size) for size in (0x18, 0x28, 8, 16, len(encoded)))
        self.pack(display + 0xe0, '<Q', view)
        self.pack(view + 0x10, '<Q', doc)
        self.pack(doc + 0x18, '<2Q', array, 1)
        self.pack(array, '<Q', paragraph)
        self.pack(paragraph, '<2Q', buffer, len(encoded) // 2)
        self.data[buffer:buffer + len(encoded)] = encoded
        return buffer

    def read(self, address, size, slot, owner, span):
        self.command_id += 1
        self.requests.append((address, size, slot, owner, span))
        self.counts[address] = self.counts.get(address, 0) + 1
        if self.on_read:
            self.on_read(address, size, self.counts[address])
        if struct.unpack_from('<Q', self.data, slot)[0] != owner:
            raise NativeReadError('owner_anchor_mismatch')
        if not 0 < size <= 4096 or address < owner or address + size > owner + span:
            raise AssertionError('unbounded fixture read')
        return bytes(self.data[address:address + size])

    def object_fields(self, address, vtable_rva, fields):
        self.command_id += 1
        if struct.unpack_from('<Q', self.data, address)[0] != self.module_base + vtable_rva:
            raise NativeReadError('object_vtable_mismatch')
        return {(offset, size): bytes(self.data[address + offset:address + offset + size]) for offset, size in fields}

    def probe(self, **kwargs):
        return probe(self, build_id=BUILD_ID, activity=self.activity, hints=HINT_NAMES, **kwargs)


class CurrentMenuFixtureTests(unittest.TestCase):
    def test_fresh_paths_offsets_and_label_share_one_rechecked_packet(self):
        memory = MemoryFixture()
        result = memory.probe()
        self.assertTrue(result['packet_consistent'], result.get('error'))
        focused = result['focused_candidate']
        self.assertEqual(focused['label'], 'Options')
        self.assertEqual(focused['fields']['_isFocused']['offset'], '0x234')
        self.assertEqual([item['label'] for item in result['controls']], ['Start', 'Options', 'Exit'])
        self.assertTrue(focused['visible_within_root'])
        self.assertIsNone(focused['visible_in_game'])
        self.assertFalse(result['product_eligible'])
        self.assertFalse(result['atomic_snapshot'])
        self.assertFalse(result['active_view_verified'])
        self.assertIsNone(result['generation'])
        self.assertEqual(result['object_lifetime'], 'unproven')
        self.assertTrue(any(not item[-1]['own_visible'] for item in result['negative_controls']))
        self.assertNotEqual(focused['fields']['_isFocused']['offset'], '0xbb')
        self.assertTrue(all(address < len(memory.data) for address, *_ in memory.requests))

    def test_hint_tree_retains_only_approved_names(self):
        old = {'root': {'display_address': '0xdeadbeef', 'traits': '0x99999',
                        'children': [{'name': {'value': value}, 'old_offset': 0xbb} for value in HINT_NAMES]}}
        self.assertEqual(name_hints(old), sorted(HINT_NAMES))
        with self.assertRaisesRegex(ValueError, 'missing_required_names'):
            name_hints({'root': {'name': {'value': 'instance82'}}})

    def test_six_current_labels_and_positions_are_discovered_without_old_values(self):
        labels = ('Continue', 'Social', 'Game Extras', 'Options', 'Help and Info', 'Exit')
        memory = MemoryFixture(labels)
        memory.pack(memory.instances[1] + memory.offsets['_isFocused'], '<B', 0)
        memory.pack(memory.instances[3] + memory.offsets['_isFocused'], '<B', 1)
        result = memory.probe()
        self.assertTrue(result['packet_consistent'], result.get('error'))
        self.assertEqual([item['label'] for item in result['controls']], list(labels))
        self.assertEqual(result['focused_candidate']['label'], 'Options')

    def test_recorded_thirteen_level_shape_is_bounded_and_checked(self):
        memory = MemoryFixture()
        shape = [(186, 7), (183, 3), (180, 3), (174, 6), (156, 18),
                 (142, 14), (121, 21), (107, 14), (87, 20), (75, 12),
                 (13, 62), (3, 10), (0, 3)]
        containers = [memory.traits + 0x28] + [memory.alloc(32) for _ in shape[1:]]
        for index, ((base, count), address) in enumerate(zip(shape, containers)):
            array = memory.alloc(count * 64)
            parent = containers[index + 1] if index + 1 < len(containers) else 0
            memory.pack(address, '<4Q', base, parent, array, count)
            for local in range(count):
                memory.pack(array + local * 64, '<QqIi', 0, -1, 11 << 6, local)
            if index == 0:
                memory.pack(array, '<QqIi', memory.string('_isFocused'), -1, 5 << 6, memory.offsets['_isFocused'])
        result = memory.probe()
        self.assertTrue(result['packet_consistent'], result.get('error'))
        found = result['catalog_shapes'][hex(memory.traits)]
        self.assertEqual(found['depth'], 13)
        self.assertEqual(found['total_slots'], 193)
        self.assertTrue(found['slot_index_continuity'])
        self.assertEqual(result['focused_candidate']['class']['qualified_name'], 'fixture::FixtureControl')
        memory.pack(containers[5], '<Q', shape[5][0] + 1)
        bad = memory.probe()
        self.assertFalse(bad['packet_consistent'])
        self.assertEqual(bad['error']['message'], 'slot_inherited_index_discontinuity')

    def test_trait_cycle_and_seventeen_level_chain_are_rejected(self):
        memory = MemoryFixture()
        memory.pack(memory.traits + 0x30, '<Q', memory.traits + 0x28)
        result = memory.probe()
        self.assertFalse(result['packet_consistent'])
        self.assertEqual(result['error']['message'], 'slot_container_cycle')
        memory = MemoryFixture()
        old_parent = struct.unpack_from('<Q', memory.data, memory.traits + 0x30)[0]
        containers = [memory.alloc(32) for _ in range(15)]
        memory.pack(memory.traits + 0x30, '<Q', containers[0])
        for index, address in enumerate(containers):
            parent = containers[index + 1] if index + 1 < len(containers) else old_parent
            memory.pack(address, '<4Q', 4, parent, 0, 0)
        result = memory.probe()
        self.assertFalse(result['packet_consistent'])
        self.assertEqual(result['error']['message'], 'slot_chain_depth_exceeds_16')

    def test_final_object_request_finishing_after_deadline_is_discarded(self):
        memory, clock, log = MemoryFixture(), [0.0], []
        original, calls = memory.object_fields, 0
        def late(*args):
            nonlocal calls
            calls += 1
            value = original(*args)
            if calls == 4:
                clock[0] = 2.0
            return value
        memory.object_fields = late
        with patch('native.current_menu_probe.time.monotonic', side_effect=lambda: clock[0]):
            result = memory.probe(limits=Limits(max_seconds=1), emit=log.append)
        self.assertEqual(calls, 4)
        self.assertFalse(result['packet_consistent'])
        self.assertIsNone(result['focused_candidate'])
        self.assertEqual(result['error']['message'], 'time_budget_exceeded_after_request')
        self.assertEqual(log[-1]['event'], 'failed')
        self.assertEqual(log[-1]['kind'], 'object')
        self.assertEqual(result['elapsed_seconds'], 2.0)

    def test_false_activation_latch_stops_before_scene_discovery(self):
        memory = MemoryFixture()
        memory.pack(memory.activity + 0x79, '<B', 0)
        result = memory.probe()
        self.assertTrue(result['packet_consistent'], result.get('error'))
        self.assertEqual(result['nodes_discovered'], 0)
        self.assertIsNone(result['focused_candidate'])
        self.assertIn('activity_activation_latch_is_false', result['unknown_reasons'])

    def test_handle_and_script_backlinks_are_required(self):
        for owner, offset in (('handle', 8), ('script_root', 0x10)):
            memory = MemoryFixture()
            memory.pack(getattr(memory, owner) + offset, '<Q', memory.root)
            result = memory.probe()
            self.assertFalse(result['packet_consistent'])
            self.assertIsNone(result['focused_candidate'])

    def test_hidden_ancestor_never_becomes_game_visibility(self):
        memory = MemoryFixture()
        memory.pack(memory.view + 0x6a, '<H', 0)
        result = memory.probe()
        self.assertTrue(result['packet_consistent'], result.get('error'))
        self.assertFalse(result['focused_candidate']['visible_within_root'])
        self.assertIsNone(result['focused_candidate']['visible_in_game'])
        self.assertIn('focused_candidate_not_visible_within_root', result['unknown_reasons'])

    def test_label_mutation_discards_accepted_candidate(self):
        memory = MemoryFixture()
        def mutate(address, size, count):
            if address == memory.text_buffers[1] and count == 2:
                memory.data[address] = ord('X')
        memory.on_read = mutate
        result = memory.probe()
        self.assertFalse(result['packet_consistent'])
        self.assertIsNone(result['focused_candidate'])
        self.assertIn('packet_value_changed', result['error']['message'])

    def test_failed_owner_request_keeps_exact_attempt_tuple(self):
        memory, log = MemoryFixture(), []
        def mutate(address, size, count):
            if address == memory.wrapper and count == 2:
                memory.pack(memory.activity + 0x70, '<Q', memory.root)
        memory.on_read = mutate
        result = memory.probe(emit=log.append)
        self.assertFalse(result['packet_consistent'])
        failed = next(item for item in log if item['event'] == 'failed')
        self.assertEqual(failed['request'], [memory.wrapper, 8, memory.activity + 0x70, memory.wrapper, 0x30])
        self.assertEqual(failed['error'], 'owner_anchor_mismatch')

    def test_focus_mutation_and_noncanonical_boolean_fail_closed(self):
        for moving in (True, False):
            memory = MemoryFixture()
            focus = memory.instances[1] + memory.offsets['_isFocused']
            if moving:
                def mutate(address, size, count):
                    if address == focus and count == 2:
                        memory.pack(focus, '<B', 0)
                memory.on_read = mutate
            else:
                memory.pack(focus, '<B', 2)
            result = memory.probe()
            self.assertFalse(result['packet_consistent'])
            self.assertIsNone(result['focused_candidate'])

    def test_multiple_focus_is_unknown_and_enabled_is_not_availability(self):
        memory = MemoryFixture()
        memory.pack(memory.instances[0] + memory.offsets['_isFocused'], '<B', 1)
        result = memory.probe()
        self.assertTrue(result['packet_consistent'], result.get('error'))
        self.assertIsNone(result['focused_candidate'])
        self.assertIn('focus_candidate_count:2', result['unknown_reasons'])
        self.assertTrue(result['controls'][0]['fields']['_enabled']['value'])
        self.assertFalse(result['controls'][0]['fields']['_selectable']['value'])
        self.assertIsNone(result['controls'][0]['activation_available'])

    def test_request_and_child_bounds_leave_research_unknown(self):
        memory, log = MemoryFixture(), []
        result = memory.probe(limits=Limits(max_requests=64), emit=log.append)
        self.assertFalse(result['packet_consistent'])
        self.assertEqual(result['error']['message'], 'request_budget_exceeded')
        self.assertEqual(log[-1]['event'], 'failed')
        memory = MemoryFixture()
        memory.pack(memory.root + 0xe0, '<Q', 1000000)
        result = memory.probe()
        self.assertFalse(result['packet_consistent'])
        self.assertEqual(result['error']['message'], 'child_array_invalid_or_exceeds_limit')

    def test_tagged_as3_owner_is_unknown_without_unanchored_read(self):
        memory = MemoryFixture()
        memory.pack(memory.controls[1] + 0x148, '<Q', memory.instances[1] | 1)
        result = memory.probe()
        self.assertFalse(result['packet_consistent'])
        self.assertEqual(result['error']['message'], 'tagged_or_unaligned_as3_owner_not_supported')

    def test_changed_activity_head_and_unknown_display_type_never_promote(self):
        memory = MemoryFixture()
        original, calls = memory.object_fields, 0
        def changing(*args):
            nonlocal calls
            calls += 1
            if calls == 2:
                memory.pack(memory.activity + 0x79, '<B', 0)
            return original(*args)
        memory.object_fields = changing
        result = memory.probe()
        self.assertFalse(result['packet_consistent'])
        self.assertIn('packet_object_changed', result['error']['message'])
        memory = MemoryFixture()
        memory.pack(memory.navigation, '<Q', memory.module_base + 123)
        result = memory.probe()
        self.assertFalse(result['packet_consistent'])
        self.assertTrue(result['diagnostics'])


COLLECTOR = Path(__file__).resolve().parent / 'build-current-menu/elite-native-collector.exe'


class CoordinatorGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.session = self.project / 'runtime/sessions/test-session'
        self.session.mkdir(parents=True)
        self.path = self.session / 'state.json'
        self.active_path = self.project / 'runtime/active.json'
        self.state = {'session_id': 'test-session', 'session_directory': str(self.session),
                      'phase': 'observing', 'accepting_commands': True, 'game_owned': False,
                      'launch_token': 'a' * 32, 'build_id': BUILD_ID,
                      'runner': {'pid': 101, 'creation': 201, 'path': str(self.project / 'python.exe')},
                      'game': {'pid': 102, 'creation': 202, 'path': str(self.project / 'Game.exe')}}
        self.save()

    def save(self, state=None, active=None):
        self.path.write_text(json.dumps(self.state if state is None else state))
        self.active_path.write_text(json.dumps(self.state if active is None else active))

    def check(self, **kwargs):
        return require_current_state(self.project, self.path, runner_alive=kwargs.get('alive', lambda _: True))

    def test_active_observation_only_worker_is_allowed_without_game_ownership(self):
        state, raw, evidence = self.check()
        self.assertFalse(state['game_owned'])
        self.assertEqual(evidence['state_sha256'], hashlib.sha256(raw).hexdigest())
        self.assertTrue(evidence['worker_identity_verified'])
        self.assertIn('no_input', evidence['scope'])

    def test_copied_state_is_rejected_before_collector_start(self):
        copied = self.project / 'copied-state.json'
        copied.write_text(self.path.read_text())
        with patch.object(probe_module, 'ROOT', self.project), patch.object(probe_module, 'ProbeSession') as collector:
            with self.assertRaisesRegex(ValueError, 'canonical_session_file'):
                probe_module.main(['--state', str(copied), '--activity', '0x1000', '--output', str(self.project / 'out'),
                                   '--collector', str(self.project / 'collector.exe')])
            collector.assert_not_called()
        self.assertFalse((self.project / 'out').exists())

    def test_other_active_session_token_game_and_runner_are_rejected(self):
        for field, value in (('launch_token', 'b' * 32), ('session_id', 'another-session'),
                             ('game', {**self.state['game'], 'creation': 999}),
                             ('runner', {**self.state['runner'], 'creation': 999})):
            with self.subTest(field=field):
                self.save(active={**self.state, field: value})
                with self.assertRaisesRegex(ValueError, 'active_and_session_identity_mismatch'):
                    self.check()

    def test_closing_stopped_dead_or_nonaccepting_worker_is_rejected(self):
        for field, value in (('phase', 'stopping'), ('phase', 'closed'), ('phase', 'failed'),
                             ('accepting_commands', False), ('close_requested', {'id': 'close'}),
                             ('game_still_running', False)):
            with self.subTest(field=field, value=value):
                self.save(active={**self.state, field: value})
                with self.assertRaisesRegex(ValueError, 'not_accepting_observation'):
                    self.check()
        self.save()
        with self.assertRaisesRegex(ValueError, 'worker_not_alive'):
            self.check(alive=lambda _: False)
        (self.session / 'stop.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'stop_requested'):
            self.check()

    def test_stop_queued_during_worker_check_is_rejected(self):
        def stop(_):
            (self.session / 'stop.json').write_text('{}')
            return True
        with self.assertRaisesRegex(ValueError, 'stop_requested'):
            self.check(alive=stop)

    def test_session_local_phase_must_also_allow_observation(self):
        self.save(state={**self.state, 'phase': 'closed'})
        with self.assertRaisesRegex(ValueError, 'not_accepting_observation'):
            self.check()


class BatchCompletionTests(unittest.TestCase):
    def test_end_failure_clears_discovered_candidate(self):
        memory = MemoryFixture()
        memory.begin = lambda *_: None
        def failed_end():
            raise NativeReadError('packet_anchor_changed_at_end')
        memory.end = failed_end
        result = probe_module.probe_batched(memory, build_id=BUILD_ID, activity=memory.activity, hints=HINT_NAMES)
        self.assertFalse(result['packet_consistent'])
        self.assertIsNone(result['focused_candidate'])
        self.assertEqual(result['error']['message'], 'packet_anchor_changed_at_end')

    def test_end_deadline_cannot_leave_candidate_successful(self):
        memory = MemoryFixture()
        clock = [0.0]
        memory.begin = lambda *_: None
        def late_end():
            clock[0] = 2.0
            return {'validated': True}
        memory.end = late_end
        with patch.object(probe_module.time, 'monotonic', side_effect=lambda: clock[0]):
            result = probe_module.probe_batched(memory, build_id=BUILD_ID, activity=memory.activity,
                hints=HINT_NAMES, limits=Limits(max_seconds=1))
        self.assertFalse(result['packet_consistent'])
        self.assertIsNone(result['focused_candidate'])
        self.assertEqual(result['error']['message'], 'packet_time_limit_exceeded_after_end')

    def test_successful_end_is_retained_with_research_scope(self):
        memory = MemoryFixture()
        memory.begin = lambda *_: None
        memory.end = lambda: {'validated': True, 'packet_id': 1}
        result = probe_module.probe_batched(memory, build_id=BUILD_ID, activity=memory.activity, hints=HINT_NAMES)
        self.assertTrue(result['packet_consistent'], result.get('error'))
        self.assertTrue(result['packet_end']['validated'])
        self.assertFalse(result['product_eligible'])


@unittest.skipUnless(COLLECTOR.is_file(), 'build the separate current-menu collector first')
class OwnProcessProtocolTests(unittest.TestCase):
    def test_object_extension_and_existing_adapter_read_share_own_session(self):
        fixture = subprocess.Popen([str(COLLECTOR), '--fixture'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            ready = json.loads(fixture.stdout.readline())['payload']
            game = {'pid': fixture.pid, 'creation': int(ready['creation_filetime']), 'path': str(COLLECTOR)}
            build = hashlib.sha256(COLLECTOR.read_bytes()).hexdigest()
            address, slot, object_address = int(ready['address'], 0), int(ready['owner_address'], 0), int(ready['address'], 0) + 256
            text = b'EliteAccessOwnProcessFixture'
            with tempfile.TemporaryDirectory() as temp:
                output = Path(temp) / 'native.jsonl'
                with ProbeSession(COLLECTOR, game, build, output=output) as session:
                    self.assertEqual(session.read(address, len(text), slot, address, 4096), text)
                    fields = session.object_fields(object_address, int(ready['vtable_rva'], 0), ((0, 8), (8, 16)))
                    self.assertEqual(len(fields[(0, 8)]), 8)
                    with self.assertRaisesRegex(NativeReadError, 'object_vtable_mismatch'):
                        session.object_fields(object_address, 0, ((0, 8),))
                    self.assertEqual(session.read(address, len(text), slot, address, 4096), text)
                    with self.assertRaisesRegex(NativeReadError, 'object_field_unstable'):
                        session.object_fields(object_address, int(ready['vtable_rva'], 0), ((3840, 8),))
                    self.assertEqual(session.read(address, len(text), slot, address, 4096), text)
                records = [json.loads(line) for line in output.read_text().splitlines()]
                self.assertEqual([r['payload']['command_id'] for r in records if 'command_id' in r['payload']], list(range(1, 7)))
                self.assertEqual(sum(r['kind'] == 'native_identity' for r in records), 1)
                self.assertEqual(records[-1]['kind'], 'native_metrics')
                self.assertEqual(records[-1]['payload']['sha256']['calls'], 1)
        finally:
            if fixture.poll() is None:
                fixture.stdin.write('exit\n')
                fixture.stdin.flush()
                fixture.wait(timeout=5)
            for pipe in (fixture.stdin, fixture.stdout, fixture.stderr):
                pipe.close()


if __name__ == '__main__':
    unittest.main()
