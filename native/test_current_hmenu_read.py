"""Exercise the retained card reader against an invented typed scene."""
from dataclasses import replace
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from elite_access.native_client import NativeReadError
from elite_access.observation_context import FenceRejected
from native import current_hmenu_read as hmenu
from native import current_options_hmenu_enabled as options_enabled
from native.current_menu_content import CurrentContent, PreparedCurrentMenu, VISIBLE_SCOPE, _Project
from native.current_menu_probe import Limits, MenuPacket, number
from native.menu_discovery import DiscoveryPacket
from native.module_watch import ModuleWatchReads
from native.ui_scheduler_registry import REGISTRY_LOCKS_REQUEST, _same_unlocked_registry_locks

from native.test_help_menu_probe import HelpMemory


class CardMemory(HelpMemory):
    def __init__(self, *, options=False):
        super().__init__(count=3)
        self.closed = self.connection_failed = False
        self.named = self.alloc(16)
        self.anchor = self.alloc(8)
        self.pack(self.anchor, '<Q', self.named)
        self.focus_key = (self.named, 8, self.anchor, self.named, 16)
        self.select(0)

        scope, initial_label = hmenu.SCOPE, 'Report Issue'
        if options:
            scope, initial_label = hmenu.OPTIONS_SCOPE, 'Controls'
            panel_traits = self.make_traits(hmenu.PANEL_CLASSES[scope], [('menu', 3, 0x260)])
            self.pack(number(self.panel_info['as3']) + 0x28, '<Q', panel_traits)
            self.set_text(self.label_nodes[0], initial_label)
            self.set_text(self.label_nodes[1], 'Clear Save')
            self.pack(number(self.rows[1]['as3']) + 0x235, '<B', 0)

        traits = self.make_traits(hmenu.SKIN_CLASS, [
            ('labelField', 3, 0x240), ('descriptionField', 3, 0x248)])
        self.descriptions, self.description_buffers = [], []
        for index, (skin, label) in enumerate(zip(self.skins, self.label_nodes)):
            self.pack(number(skin['as3']) + 0x28, '<Q', traits)
            display = self.node(kind='text')
            description = self.attach(display, self.basic_t, text=True)
            self.link(skin, 0x248, description)
            self.set_children(number(skin['display']), [label, display])
            self.descriptions.append(display)
            self.description_buffers.append(self.set_text(display, f'Description {index}'))

        self.chain = self.plan.panel['chain']
        cold = SimpleNamespace(read=self.read, limits=Limits(), pending_late_texts=[], pending_text_validators=[])
        graph = DiscoveryPacket(cold, self.module_base)
        graph.collect_current_chain(self.chain, defer_text=True)
        panel = graph.artifacts['panel-summary.json']
        renderer = graph.artifacts['renderer-summary.json']
        scene = (*tuple(hmenu._identity(panel[key]) for key in hmenu.SCENE),
                 hmenu._identity(panel['panels'][0]), hmenu._identity(renderer['nodes'][1]),
                 (number(self.renderer_info['as3']), self.renderer_d))
        vector = {key: number(renderer['logical_renderer_vector'][key])
                  for key in ('address', 'owner_slot', 'data')}
        rows = tuple(_Project.item(row, wanted=hmenu.ROW_CLASS) for row in renderer['controls'])
        root = _Project.item(panel['root_app'])
        content = CurrentContent('menu:screen', 'control:old', role='button', label=initial_label,
                                 focused=True, position=1, count=len(rows), position_scope=VISIBLE_SCOPE,
                                 local_enabled=True if options else None)
        baseline = PreparedCurrentMenu(content, 'screen', 'old', scope,
                                       (('description', 'Description 0'),))
        fence = SimpleNamespace(baseline_packet_id=self.command_id, retired=False, _hmenu_dispatch_record=None)
        route = SimpleNamespace(check=lambda io: None)
        self.program = hmenu.HMenuReadProgram(route, baseline, self, fence, self.chain,
            hmenu._Catalogs(tuple(graph.current_catalogs.values())), scene, rows, vector, self.focus_key,
            root, {}, {'visible_vector': vector})
        self.requests.clear()

    def select(self, index):
        self.set_index(index)
        self.pack(self.named, '<Q', number(self.rows[index]['as3']))

    def begin(self, max_requests, max_ms):
        self.command_id += 1
        self.packet_id = self.command_id
        self.receipt = {'packet_id': self.packet_id, 'pid': self.game['pid'],
                        'creation_filetime': str(self.game['creation']), 'build_id': self.build_id,
                        'product_eligible': False, 'atomic_snapshot': False}
        return {**self.receipt, 'command_id': self.command_id, 'pending': True, 'validated': False,
                'mapping_validation': 'packet_observed_pages_ranges_end_pending_v3'}

    def end(self):
        packet = self.packet_id
        count = self.command_id - packet
        self.command_id += 1
        self.packet_id = None
        return {**self.receipt, 'command_id': self.command_id,
                'first_command_id': packet + 1 if count else 0, 'last_command_id': packet + count if count else 0,
                'commands': count, 'pending': False, 'validated': True,
                'identity_and_file_verified_at_end': not self.end_failure,
                'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3',
                'anchor_validation': 'per_request_and_end'}

    end_retry = end

    def refresh(self, *, guard=lambda: None):
        with patch.object(hmenu, '_require_unique_main_menu', return_value=None):
            return hmenu.read_current_hmenu(self.program, self, guard=guard, emit=lambda row: None)


class CurrentHMenuReadTests(unittest.TestCase):
    def retained_dispatch(self, memory):
        owner = memory.alloc(0x50)
        slot = memory.alloc(8)
        memory.pack(owner, '<80s', bytes(0x50))
        memory.pack(slot, '<Q', owner)
        key = (owner + 4, 0x4c, slot, owner, 0x50)
        memory.program.fence._hmenu_dispatch_record = ('read', key, bytes(0x4c), 0x4c)
        return owner, key

    def test_change_in_dispatch_readers_keeps_current_card_and_validates_end(self):
        memory = CardMemory()
        memory.select(1)
        owner, key = self.retained_dispatch(memory)

        def registered_root(reads, chain):
            self.assertEqual(chain, memory.chain)
            first = reads.read(*key)
            memory.pack(owner + 0x4c, '<I', 1)
            self.assertEqual(reads.read(*key), first)

        with patch.object(hmenu, '_require_unique_main_menu', side_effect=registered_root):
            prepared, result = hmenu.read_current_hmenu(
                memory.program, memory, guard=lambda: None, emit=lambda row: None)
        self.assertEqual(prepared.content.position, 2)
        self.assertTrue(result['dispatch_readers_changed_at_root'])
        self.assertTrue(result['packet_end']['validated'])
        self.assertEqual(memory.requests.count(key), 3)
        self.assertIsNone(memory.packet_id)

    def test_dispatch_projection_rejects_writer_other_field_or_alias(self):
        for changed in ('writer', 'pending', 'vector', 'alias'):
            with self.subTest(changed=changed):
                memory = CardMemory()
                owner, key = self.retained_dispatch(memory)

                def registered_root(reads, _chain):
                    reads.read(*key)
                    if changed == 'alias':
                        reads.read(owner + 0x4c, 4, key[2], owner, 0x50)
                    offset, current = {'writer': (0x4c, 0x10000001), 'pending': (0x48, 1),
                                       'vector': (0x40, 8), 'alias': (0x4c, 1)}[changed]
                    memory.pack(owner + offset, '<I', current)
                    reads.read(*key)

                with patch.object(hmenu, '_require_unique_main_menu', side_effect=registered_root):
                    with self.assertRaisesRegex(ValueError, 'registered_dispatch_changed'):
                        hmenu.read_current_hmenu(memory.program, memory, guard=lambda: None, emit=lambda row: None)
                self.assertIsNone(memory.packet_id)

    def test_new_alias_blocks_ending_a_packet_with_projected_dispatch_count(self):
        memory = CardMemory()
        owner, key = self.retained_dispatch(memory)
        io = ModuleWatchReads(memory, Limits())
        io.saved[key] = bytes(0x4c)
        io.saved[owner + 0x4c, 4, key[2], owner, 0x50] = bytes(4)
        with self.assertRaisesRegex(ValueError, 'registered_dispatch_count_aliased'):
            hmenu._recheck_structure(io, memory.program, (key,), root_readers_changed=True)

    def test_move_reads_current_selected_title_and_description_only(self):
        memory = CardMemory()
        memory.select(1)
        label_buffer = memory.set_text(memory.label_nodes[1], 'Fresh title')
        description_buffer = memory.set_text(memory.descriptions[1], 'Fresh description \u2603')
        prepared, result = memory.refresh()
        self.assertEqual(prepared.content.label, 'Fresh title')
        self.assertEqual(prepared.context_texts, (('description', 'Fresh description \u2603'),))
        self.assertEqual((prepared.content.position, prepared.content.count), (2, 3))
        self.assertEqual(prepared.context_fingerprint, memory.program.baseline.context_fingerprint)
        self.assertIsNone(prepared.content.local_enabled)
        self.assertIsNone(prepared.content.enabled)
        self.assertTrue(result['packet_end']['identity_and_file_verified_at_end'])
        self.assertLess(result['request_count'], hmenu.MAX_REQUESTS)
        read_addresses = {request[0] for request in memory.requests}
        self.assertTrue({label_buffer, description_buffer} <= read_addresses)
        self.assertTrue(set(memory.buffers + memory.description_buffers).isdisjoint(read_addresses))

    def test_rejects_a_different_panel_and_disagreeing_named_focus(self):
        memory = CardMemory()
        memory.set_index(1)
        with self.assertRaisesRegex(ValueError, 'named_index_onehot_disagrees'):
            memory.refresh()
        memory.select(1)
        replacement = memory.node()
        memory.attach(replacement, memory.panel_t)
        memory.set_children(memory.inner_d, [replacement])
        with self.assertRaises(ValueError):
            memory.refresh()
        self.assertIsNone(memory.packet_id)

    def test_rejects_focus_movement_during_text_read(self):
        memory = CardMemory()
        memory.select(1)

        def move_during_description(address, _size, _count):
            if address == memory.description_buffers[1]:
                memory.select(2)

        memory.on_read = move_during_description
        with self.assertRaisesRegex(NativeReadError, 'owner_anchor_mismatch'):
            memory.refresh()
        self.assertIsNone(memory.packet_id)

    def test_rejects_title_change_between_the_two_text_reads(self):
        memory = CardMemory()
        memory.select(1)

        def move_during_description(address, _size, count):
            if address == memory.description_buffers[1] and count == 1:
                memory.set_text(memory.label_nodes[1], 'Another title')

        memory.on_read = move_during_description
        with self.assertRaisesRegex(NativeReadError, 'owner_anchor_mismatch'):
            memory.refresh()
        self.assertIsNone(memory.packet_id)

    def test_verified_native_end_and_unsuperseded_guard_are_required(self):
        memory = CardMemory()
        memory.end_failure = True
        with self.assertRaisesRegex(ValueError, 'native_packet_unverified'):
            memory.refresh()
        memory.end_failure = False
        calls = 0

        def supersede():
            nonlocal calls
            calls += 1
            if calls == 3:
                raise FenceRejected('input_changed_before_packet')

        with self.assertRaisesRegex(FenceRejected, 'hmenu_input_superseded'):
            memory.refresh(guard=supersede)
        self.assertIsNone(memory.packet_id)

    def test_wrong_session_fails_before_begin(self):
        memory = CardMemory()
        program = replace(memory.program, session=object())
        with self.assertRaisesRegex(ValueError, 'reader_changed'):
            hmenu.read_current_hmenu(program, memory, guard=lambda: None, emit=lambda row: None)
        self.assertIsNone(memory.packet_id)


class CurrentOptionsCardReadTests(unittest.TestCase):
    @staticmethod
    def read_declared_slot(view, named, *, local_value):
        # The real ABI/name/lookup evidence is exercised separately. This
        # fixture supplies an ordinary slot whose actual value still enters
        # the live ledger through the new selected named owner.
        assert local_value
        offset = 0x235
        address = named['as3'] + offset
        raw = view.read(address, 1, named['owner_slot'], named['as3'], offset + 1)
        return {'local_enabled_evidence': {'local_enabled': raw == b'\1', 'current_field': {
            'address': hex(address), 'owner_slot': hex(named['owner_slot']), 'expected_owner': hex(named['as3']),
            'span': offset + 1, 'size': 1, 'binding': {'offset_or_index': offset}}}}

    def test_move_binds_disabled_clear_save_to_new_row_only(self):
        memory = CardMemory(options=True)
        self.assertTrue(memory.program.baseline.content.local_enabled)
        memory.select(1)
        with patch.object(options_enabled, '_collect', self.read_declared_slot):
            prepared, result = memory.refresh()
        self.assertEqual((prepared.scope, prepared.content.label, prepared.content.position),
                         ('supported_options', 'Clear Save', 2))
        self.assertIs(prepared.content.local_enabled, False)
        self.assertIsNone(prepared.content.enabled)
        self.assertTrue(result['packet_end']['identity_and_file_verified_at_end'])
        row = memory.program.rows[1]
        address = row['as3'] + 0x235
        self.assertEqual({key[2] for key in memory.requests if key[:2] == (address, 1)},
                         {memory.focus_key[0], row['owner_slot']})
        self.assertTrue(all(key[0] != memory.program.rows[0]['as3'] + 0x235 for key in memory.requests))

    def test_local_slot_change_during_description_rejects_packet(self):
        memory = CardMemory(options=True)
        memory.select(1)
        address = memory.program.rows[1]['as3'] + 0x235

        def change_after_first_enabled_reads(raw_address, _size, _count):
            if raw_address == memory.description_buffers[1]:
                memory.pack(address, '<B', 1)

        memory.on_read = change_after_first_enabled_reads
        with patch.object(options_enabled, '_collect', self.read_declared_slot):
            with self.assertRaisesRegex(ValueError, 'packet_value_changed|late_owned_value_changed'):
                memory.refresh()
        self.assertIsNone(memory.packet_id)

    def test_local_sample_rejects_alternate_owner_and_noncanonical_byte(self):
        for invalid in ('changed_vector_alias', 'noncanonical'):
            with self.subTest(invalid=invalid):
                memory = CardMemory(options=True)
                memory.select(1)
                row = memory.program.rows[1]
                address = row['as3'] + 0x235
                if invalid == 'noncanonical':
                    memory.pack(address, '<B', 2)
                read = memory.read

                def read_alias(*key):
                    raw = read(*key)
                    return b'\1' if invalid == 'changed_vector_alias' and key[:3] == (
                        address, 1, row['owner_slot']) else raw

                with patch.object(memory, 'read', read_alias), patch.object(options_enabled, '_collect', self.read_declared_slot):
                    with self.assertRaisesRegex(ValueError, 'dual_owner_value_disagrees'):
                        memory.refresh()
                self.assertIsNone(memory.packet_id)

    def test_named_receiver_cannot_disagree_with_vector_vtable(self):
        memory = CardMemory(options=True)
        memory.select(1)
        row = memory.program.rows[1]
        read = memory.read

        def read_alias(*key):
            raw = read(*key)
            if key[:3] == (row['as3'], 8, memory.focus_key[0]):
                return (memory.module_base + 0x04e15998).to_bytes(8, 'little')
            return raw

        with patch.object(memory, 'read', read_alias), patch.object(options_enabled, '_collect') as collect:
            with self.assertRaisesRegex(ValueError, 'selected_owner_disagrees'):
                memory.refresh()
            collect.assert_not_called()
        self.assertIsNone(memory.packet_id)


class HMenuRootLockTests(unittest.TestCase):
    def test_one_module_read_retains_writer_and_slow_word_validation(self):
        rva, size = REGISTRY_LOCKS_REQUEST
        for fast, slow in ((0, 0), (1, 0), (0x0fffffff, 0), (0x10000000, 0),
                           (0xf0000001, 0), (0, 1), (0, 0x10000000)):
            with self.subTest(fast=fast, slow=slow):
                full = fast.to_bytes(4, 'little') + slow.to_bytes(4, 'little')
                calls = []

                def module_read(address, width):
                    calls.append((address, width))
                    return full[address - rva:address - rva + width]

                projection = hmenu._root_module_read(SimpleNamespace(module_read=module_read), rva, size)
                self.assertEqual(calls, [(rva + 3, 5)])
                self.assertEqual(projection[3:], full[3:])
                self.assertEqual(_same_unlocked_registry_locks(bytes(8), projection),
                                 _same_unlocked_registry_locks(bytes(8), full))

    def test_reader_count_change_survives_without_exempting_control_changes(self):
        rva, size = REGISTRY_LOCKS_REQUEST
        full = bytearray(8)
        calls = []

        def module_read(address, width):
            calls.append((address, width))
            return bytes(full[address - rva:address - rva + width])

        session = SimpleNamespace(packet_id=1, module_size=rva + 4096, module_read=module_read)
        io = ModuleWatchReads(session, Limits())
        io.phase = 'registry_collection'
        self.assertEqual(hmenu._root_module_read(io, rva, size), bytes(8))
        full[0] = 1
        self.assertEqual(hmenu._root_module_read(io, rva, size), bytes(8))
        self.assertEqual(tuple(io.modules), ((rva + 3, 5),))
        io.phase = 'end_recheck'
        self.assertEqual(io.module_read(rva + 3, 5), bytes(5))
        full[3] = 0x10
        with self.assertRaisesRegex(ValueError, 'module_packet_value_changed'):
            io.module_read(rva + 3, 5)
        self.assertEqual(calls, [(rva + 3, 5)] * 4)


if __name__ == '__main__':
    unittest.main()
