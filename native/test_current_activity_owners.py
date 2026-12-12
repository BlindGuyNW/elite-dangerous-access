import struct
from types import SimpleNamespace
import unittest

from native.current_activity_owners import read_current_activity_owners
from native.current_menu_probe import BUILD_ID, VT
from native.registered_ui import RegisteredResourceChain


MAIN = ('MainMenuActivity', 0x5615010, 0x56150d0, 0x482e6e0, 0x481ec60, 0x190)
PAUSE = ('PauseMenuActivity', 0x5616958, 0x5616a18, 0x482f7c0, 0x481ee00, 0xb8)
TRAINING = ('TrainingMissionSelectorActivity', 0x561a2c8, 0x561a388, 0x4834210, 0x481ef60, 0xe0)


class Memory:
    def __init__(self):
        self.base = 0x140000000
        self.session = SimpleNamespace(packet_id=7, build_id=BUILD_ID, module_base=self.base)
        self.phase, self.limits = 'test_uncached', None
        self.resource, self.resource_slot, self.manager = 0x20000000, 0x20003010, 0x20004000
        self.sentinel = self.resource + 0x18
        self.published_sentinel = self.resource + 8
        holder, movie, script, stage, root = (0x20010000, 0x20020000, 0x20030000, 0x20040000, 0x20050000)
        self.memory, self.modules = {}, {}
        self.calls, self.before = [], lambda kind, args: None
        for address, value in ((self.resource_slot, self.resource), (self.resource + 0x100, self.manager),
                (self.resource + 0x3a8, holder), (holder + 0x18, movie), (movie + 0x18, script),
                (script + 0x10, movie), (script + 0x198, stage), (stage + 0x110, root), (root + 0x38, stage)):
            self.pack(address, '<Q', value)
        for address, vtable in ((self.resource, VT['resource']), (holder, VT['holder']), (movie, VT['movie']),
                                (script, VT['script_root']), (stage, 0x04df3478), (root, VT['container'])):
            self.pack(address, '<Q', self.base + vtable)
        self.modules[VT['resource'] + 0x68] = struct.pack('<Q', self.base + 0x45535b0)
        self.modules[VT['resource'] + 0x70] = struct.pack('<Q', self.base + 0x456dc40)
        self.pack(self.resource + 0xb8, '<QqI', 0, -1, 0)
        self.list_receivers([])
        self.chain = RegisteredResourceChain(self, self.base, []).chain(self.resource, self.resource_slot, self.manager)
        self.calls.clear()

    def pack(self, address, fmt, *values):
        self.memory.update((address + i, byte) for i, byte in enumerate(struct.pack(fmt, *values)))

    def get(self, address, size):
        return bytes(self.memory[address + i] for i in range(size))

    def read(self, address, size, slot, expected_owner, span):
        args = address, size, slot, expected_owner, span
        self.calls.append(('read', args))
        self.before('read', args)
        if self.get(slot, 8) != struct.pack('<Q', expected_owner) or not expected_owner <= address < address + size <= expected_owner + span:
            raise ValueError('fixture_owner_anchor_mismatch')
        return self.get(address, size)

    def object_fields(self, address, expected_vtable, fields):
        args = address, expected_vtable, fields
        self.calls.append(('object_fields', args))
        self.before('object_fields', args)
        if self.get(address, 8) != struct.pack('<Q', self.base + expected_vtable):
            raise ValueError('fixture_object_vtable_mismatch')
        return {(offset, size): self.get(address + offset, size) for offset, size in fields}

    def module_read(self, rva, size):
        args = rva, size
        self.calls.append(('module_read', args))
        self.before('module_read', args)
        return self.modules[rva][:size]

    def add_receiver(self, profile, index=0, *, latch=1):
        _name, primary, secondary, init, cleanup, handle_offset = profile
        activity = 0x20060000 + index * 0x10000
        receiver, handle, wrapper = activity + 0x80, activity + 0x1000, activity + 0x2000
        for address, value in ((activity, self.base + primary), (receiver, self.base + secondary),
                (activity + 0x70, wrapper), (activity + handle_offset, handle), (handle, self.base + VT['handle']),
                (handle + 8, self.resource), (wrapper, self.base + VT['wrapper']), (wrapper + 0x28, self.resource)):
            self.pack(address, '<Q', value)
        self.pack(activity + 0x79, '<B', latch)
        for offset, target in ((0x78, 0x9c3290), (0x88, init), (0xa0, cleanup)):
            self.modules[primary + offset] = struct.pack('<Q', self.base + target)
        return receiver

    def _list(self, sentinel, base, receivers):
        nodes = [base + 0x100 * i for i in range(len(receivers))]
        ring = [sentinel, *nodes, sentinel]
        self.pack(sentinel, '<2Q', ring[1], ring[-2])
        for index, (node, receiver) in enumerate(zip(nodes, receivers)):
            self.pack(node, '<3Q', ring[index + 2], ring[index], receiver)
        return nodes

    def list_receivers(self, receivers, *, published=()):
        count = sum(receiver != 0 for receiver in [*receivers, *published])
        self.pack(self.resource + 0xd0, '<2I', 0, count)
        self._list(self.published_sentinel, 0x20200000, published)
        return self._list(self.sentinel, 0x20100000, receivers)

    def probe(self, **kwargs):
        return read_current_activity_owners(self, build_id=BUILD_ID, module_base=self.base, chain=self.chain, **kwargs)


class CurrentActivityOwnersTests(unittest.TestCase):
    def test_three_exact_receivers_join_current_resource_and_movie(self):
        for profile in (MAIN, PAUSE, TRAINING):
            with self.subTest(activity=profile[0]):
                memory = Memory()
                receiver = memory.add_receiver(profile)
                node, = memory.list_receivers([receiver])
                observed = memory.probe()
                self.assertEqual(observed['state'], 'unique_current_typed_receiver_pending_end')
                self.assertEqual(observed['movie'], memory.chain['movie'])
                self.assertEqual(observed['native_packet_id'], 7)
                self.assertEqual(observed['unique_receiver']['activity_class'], profile[0])
                self.assertEqual(observed['unique_receiver']['receiver_owner_slot'], hex(node + 16))
                self.assertEqual(observed['unique_receiver']['handle_owner_slot'], hex(receiver - 0x80 + profile[-1]))
                self.assertTrue(observed['caller_native_end_required'])
                self.assertFalse(observed['product_eligible'])
                self.assertNotIn('world_alive', observed)

    def test_unknown_empty_inactive_and_ambiguous_remain_unverified(self):
        for case in ('unknown', 'empty', 'inactive', 'ambiguous', 'mixed'):
            with self.subTest(case=case):
                memory = Memory()
                main = memory.add_receiver(MAIN, latch=case != 'inactive')
                other = memory.add_receiver(PAUSE, 1)
                if case in ('unknown', 'mixed'):
                    memory.pack(other, '<Q', memory.base + 0x5616a00)
                rows = {'unknown': [other], 'empty': [], 'inactive': [main],
                        'ambiguous': [main, other], 'mixed': [main, other]}
                memory.list_receivers(rows[case])
                observed = memory.probe()
                self.assertEqual(observed['state'], 'current_typed_receiver_unverified')
                self.assertIsNone(observed['unique_receiver'])

    def test_published_receivers_allow_empty_pending_and_count_only_live_nodes(self):
        memory = Memory()
        receiver = memory.add_receiver(MAIN)
        memory.list_receivers([], published=[0, receiver, 0])
        result = memory.probe()
        self.assertEqual(result['schema'], 2)
        self.assertEqual(result['receiver_count'], 1)
        self.assertEqual(result['unique_receiver']['list'], 'published')
        self.assertEqual(result['unique_receiver']['node'], '0x20200100')
        self.assertEqual(result['receiver_lists']['pending']['node_count'], 0)
        self.assertEqual(result['receiver_lists']['published']['node_count'], 3)
        tombstones = result['receiver_lists']['published']['tombstones']
        self.assertEqual([item['node'] for item in tombstones], ['0x20200000', '0x20200200'])
        self.assertTrue(all(item['node_raw_hex'].endswith('0' * 16) for item in tombstones))

    def test_four_published_live_receivers_fit_existing_budget_without_uniqueness(self):
        memory = Memory()
        receivers = [memory.add_receiver(profile, index) for index, profile in
                     enumerate((MAIN, PAUSE, TRAINING, MAIN))]
        memory.list_receivers([], published=receivers)
        result = memory.probe()
        self.assertEqual(result['receiver_count'], 4)
        self.assertEqual(result['read_count'], len(memory.calls))
        self.assertLessEqual(result['read_count'], 256)
        self.assertIsNone(result['unique_receiver'])
        self.assertTrue(all(row['activity_class'] is not None for row in result['receivers']))

    def test_pending_and_published_compete_and_duplicate_is_rejected(self):
        memory = Memory()
        main, pause = memory.add_receiver(MAIN), memory.add_receiver(PAUSE, 1)
        memory.list_receivers([main], published=[pause])
        result = memory.probe()
        self.assertEqual([row['list'] for row in result['receivers']], ['published', 'pending'])
        self.assertIsNone(result['unique_receiver'])
        memory.list_receivers([main], published=[main])
        with self.assertRaisesRegex(ValueError, 'receiver_duplicated'):
            memory.probe()

    def test_pending_null_and_combined_physical_node_budget_are_rejected(self):
        memory = Memory()
        memory.list_receivers([0])
        with self.assertRaisesRegex(ValueError, 'pending_receiver_null'):
            memory.probe()
        memory.list_receivers([memory.add_receiver(MAIN)], published=[0] * 16)
        with self.assertRaisesRegex(ValueError, 'cycle_or_out_of_bounds'):
            memory.probe()

    def test_published_lock_requires_canonical_idle_tuple(self):
        for fields in ((1, -1, 0), (0, 0, 0), (0, -1, 1)):
            with self.subTest(fields=fields):
                memory = Memory()
                memory.pack(memory.resource + 0xb8, '<QqI', *fields)
                with self.assertRaisesRegex(ValueError, 'receiver_list_unsettled'):
                    memory.probe()

    def test_mutating_published_structure_or_either_final_lock_fails(self):
        for target in ('tombstone', 'published_header', 'published_lock', 'pending_lock'):
            with self.subTest(target=target):
                memory = Memory()
                receiver = memory.add_receiver(MAIN)
                memory.list_receivers([], published=[0, receiver])
                address, size, occurrence, value = {
                    'tombstone': (0x20200000, 24, 2, (0x20200010, '<Q', receiver)),
                    'published_header': (memory.published_sentinel, 16, 2,
                        (memory.published_sentinel, '<Q', memory.published_sentinel)),
                    'published_lock': (memory.resource + 0xb8, 20, 3,
                        (memory.resource + 0xb8, '<Q', 1)),
                    'pending_lock': (memory.resource + 0xd0, 8, 3,
                        (memory.resource + 0xd0, '<I', 1)),
                }[target]
                seen = 0

                def change(kind, args):
                    nonlocal seen
                    if kind == 'read' and args[:2] == (address, size):
                        seen += 1
                        if seen == occurrence:
                            memory.pack(*value)

                memory.before = change
                with self.assertRaisesRegex(ValueError, 'dependency_changed'):
                    memory.probe()

    def test_duplicate_receiver_bad_backlink_and_locked_or_bad_count_fail(self):
        for case, reason in (('duplicate', 'receiver_duplicated'), ('backlink', 'backlink_disagrees'),
                             ('locked', 'receiver_list_unsettled'), ('count', 'receiver_list_tail_or_count_disagrees')):
            with self.subTest(case=case):
                memory = Memory()
                receiver = memory.add_receiver(MAIN)
                nodes = memory.list_receivers([receiver, receiver] if case == 'duplicate' else [receiver])
                if case == 'backlink':
                    memory.pack(nodes[0] + 8, '<Q', nodes[0])
                if case in ('locked', 'count'):
                    memory.pack(memory.resource + 0xd0, '<2I', 1 if case == 'locked' else 0, 2)
                with self.assertRaisesRegex(ValueError, reason):
                    memory.probe()

    def test_counterfeit_class_changed_virtual_slot_and_wrong_resource_fail(self):
        for case, reason in (('primary', 'object_vtable_mismatch'), ('dispatch', 'virtual_slot_changed'),
                             ('handle', 'activity_handle_resource_disagrees'),
                             ('wrapper', 'activity_wrapper_resource_disagrees')):
            with self.subTest(case=case):
                memory = Memory()
                receiver = memory.add_receiver(PAUSE)
                memory.list_receivers([receiver])
                activity = receiver - 0x80
                if case == 'primary':
                    memory.pack(activity, '<Q', memory.base + MAIN[1])
                elif case == 'dispatch':
                    memory.modules[PAUSE[1] + 0x88] = struct.pack('<Q', memory.base + MAIN[3])
                elif case == 'handle':
                    memory.pack(activity + 0x1008, '<Q', 0x22200000)
                else:
                    memory.pack(activity + 0x2028, '<Q', 0x22200000)
                with self.assertRaisesRegex(ValueError, reason):
                    memory.probe()

    def test_neighbor_unlink_and_receiver_owner_change_during_recheck_fail(self):
        for case in ('neighbor_unlink', 'owner_change'):
            with self.subTest(case=case):
                memory = Memory()
                main, pause = memory.add_receiver(MAIN), memory.add_receiver(PAUSE, 1)
                first, _second = memory.list_receivers([main, pause])
                repeated = 0

                def change(kind, args):
                    nonlocal repeated
                    if kind != 'read' or args[0] != memory.resource:
                        return
                    repeated += 1
                    if repeated == 2 and case == 'neighbor_unlink':
                        memory.pack(first, '<Q', memory.sentinel)
                    if repeated == 2 and case == 'owner_change':
                        memory.pack(memory.resource_slot, '<Q', 0x22200000)

                memory.before = change
                with self.assertRaisesRegex(ValueError, 'dependency_changed|owner_anchor_mismatch'):
                    memory.probe()

    def test_old_movie_cached_phase_closed_packet_and_budget_are_rejected(self):
        for case, reason in (('movie', 'chain_disagrees'), ('cached', 'open_uncached_packet_required'),
                             ('closed', 'open_uncached_packet_required'), ('budget', 'read_budget_exceeded')):
            with self.subTest(case=case):
                memory = Memory()
                memory.list_receivers([memory.add_receiver(MAIN)])
                if case == 'movie':
                    memory.chain['movie'] = '0x22200000'
                elif case == 'cached':
                    memory.phase = 'discovery'
                elif case == 'closed':
                    memory.session.packet_id = None
                with self.assertRaisesRegex(ValueError, reason):
                    memory.probe(**({'max_reads': 1} if case == 'budget' else {}))

    def test_phase_switch_cannot_hide_a_changed_handle_in_discovery_cache(self):
        class CacheMemory(Memory):
            def __init__(self):
                self.cache = {}
                super().__init__()

            def read(self, *args):
                if self.phase == 'discovery' and args in self.cache:
                    return self.cache[args]
                value = super().read(*args)
                self.cache[args] = value
                return value

        memory = CacheMemory()
        receiver = memory.add_receiver(MAIN)
        memory.list_receivers([receiver])
        activity = receiver - 0x80

        def change(kind, args):
            if kind == 'read' and args[0] == activity + 0x2028:
                memory.pack(activity + 0x1008, '<Q', 0x22200000)
                memory.phase = 'discovery'

        memory.before = change
        with self.assertRaisesRegex(ValueError, 'open_uncached_packet_required'):
            memory.probe()


if __name__ == '__main__':
    unittest.main()
