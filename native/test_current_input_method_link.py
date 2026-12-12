"""Owned synthetic bytes for the input method link. No live APIs."""
from types import SimpleNamespace
import unittest

from native.as3_catalog import BUILD_ID
from native.current_input_method_link import LEAF_CLASS, DECLARING_CLASS, _LinkReads, read_current_input_method_link
from native.current_named_original_method import read_current_named_original_method
from native.dropdown_expansion import _hash_namespace
from native.focus_manager_current import read_focus_manager_current
from native.test_focus_input_scope import ScopeMemory221, u30
from native.test_current_named_original_method import SELECTOR


LEAF_CODE = bytes.fromhex(
    'd03027d7d066ad092013110000d0d0d1d246ad090376d7d3120200002648'
    'd066b609120b0000d066b609d1d246a10902482748'
)


class LinkMemory(ScopeMemory221):
    def __init__(self, *, full_ancestry=False):
        super().__init__()
        self.session = SimpleNamespace(build_id=BUILD_ID, module_base=self.base, packet_id=5)
        self.phase = 'current_input_method_link'
        self._rename(self.root_t, '', 'MainMenuApp')
        self.focus_d, self.focus_s, self.focus_t = self.display_object(LEAF_CLASS)
        self.pack(self.scope_children, '<Q', self.focus_d)
        self.pack(self.focus_d + 0x38, '<Q', self.scope_d)
        self.focus_slot = self.instance + self.focus_offset
        self.pack(self.focus_slot, '<Q', self.focus_s)
        # Reserve the 32-byte synthetic callback field inside a valid allocation.
        self.focus_s = self._expand_leaf()

        _, _, self.declaring = self.display_object(DECLARING_CLASS)
        declaring_global, declaring_global_traits = self.alloc(0x30), self.alloc(0x108)
        self.pack(self.declaring + 0xe8, '<Q', declaring_global)
        self.pack(declaring_global, '<Q', self.base + 0x04dfbe30)
        self.pack(declaring_global + 0x28, '<Q', declaring_global_traits)
        self.pack(declaring_global_traits, '<Q', self.base + 0x04dfc038)
        self.pack(declaring_global_traits + 0x100, '<Q', self.file)
        self.leaf_rows = self.alloc(3 * 64)
        self.pack(self.declaring + 0x28, '<4Q', 0, 0, self.leaf_rows, 3)
        self.pack(self.focus_t + 0x28, '<4Q', 3, self.declaring + 0x28, 0, 0)
        self.leaf_table, self.leaf_values = self.alloc(24), self.alloc(64)
        self.pack(self.focus_t + 0xb8, '<Q', self.leaf_table)
        self.pack(self.leaf_table, '<3Q', self.focus_t, self.leaf_values, 2)
        self.pack(self.leaf_values + 32, '<I', 6)
        self.pack(self.leaf_values + 48, '<IIQ', 18, 0, self.declaring)

        callback_node = self.text('_handleInputFunc', 14)
        skin_node = self.text('_skin', 15)
        skin_namespace = self.namespace(self.text('core.components:UIComponent', 16))
        self.pack(skin_namespace + 0x28, '<B', 1)
        self.make_row(self.leaf_rows, self.nodes_by_name['handleInput'], self.interface_ns, 11, 1, self.file)
        self.make_row(self.leaf_rows + 64, callback_node, self.protected_ns, 2, 0x180, self.file)
        self.make_row(self.leaf_rows + 128, skin_node, skin_namespace, 3, 0xf8, self.file)
        self._operand(1197, 572, 14, '_handleInputFunc', callback_node)
        self._operand(1206, 2, 15, '_skin', skin_node)
        self.pack(self.pool + 1185 * 16, '<4I', 1, 0xffffffff, 9, 0)
        uri = b'core.components:UIComponent'
        self.data[self.record_next:self.record_next + len(uri)] = uri
        self.pack(self.original_namespaces + 48, '<II2Q', 1, 0, self.record_next, len(uri))
        bucket = _hash_namespace(2) & 127
        self.pack(self.nsmap, '<Q', len(self.namespace_rows) + 1)
        self.entry(self.nsmap, bucket, -1, bucket, 2, (1 << 64) - 1, skin_namespace)
        self.pack(self.skin_slot, '<Q', 0x1234000)
        self._leaf_original()
        if full_ancestry:
            self._expand_ancestry()

    def _expand_ancestry(self):
        # Actual V03 container cardinalities. The rows, names, offsets and
        # owners below remain invented. Put the interface in a later chunk.
        counts = (6, 55, 109, 21, 14, 20, 12, 62, 10, 3)
        containers = [self.focus_t + 0x28, self.alloc(32), self.declaring + 0x28]
        containers.extend(self.alloc(32) for _ in counts[3:])
        declarations = self.data[self.leaf_rows:self.leaf_rows + 192]
        filler = self.text('unrelatedExample', 1)
        base = sum(counts)
        for index, (container, count) in enumerate(zip(containers, counts)):
            base -= count
            parent = containers[index + 1] if index + 1 < len(containers) else 0
            table = self.alloc(count * 64)
            self.pack(container, '<4Q', base, parent, table, count)
            for offset in range(0, count * 64, 64):
                self.make_row(table + offset, filler, self.public_ns, 5, 0x190, self.file)
            if container == self.declaring + 0x28:
                self.data[table + 64:table + 192] = declarations[64:]
                self.leaf_rows = table
                self.data[table + 100 * 64:table + 101 * 64] = declarations[:64]


    def _rename(self, traits, namespace, name):
        self.pack(traits + 0xd8, '<2Q', self.namespace(self.text(namespace, 14)), self.text(name, 15))

    def _expand_leaf(self):
        expanded = self.alloc(0x210)
        self.data[expanded:expanded + 0x100] = self.data[self.focus_s:self.focus_s + 0x100]
        self.pack(self.focus_d + 0x150, '<Q', expanded)
        self.pack(self.focus_slot, '<Q', expanded)
        self.callback_slot, self.skin_slot = expanded + 0x180, expanded + 0xf8
        return expanded

    def _operand(self, index, ns, sid, name, node):
        self.pack(self.pool + index * 16, '<4I', ns, 0xffffffff, sid, 0)
        self.install_string(sid, name)
        self.pack(self.names + sid * 8, '<Q', node)

    def _leaf_original(self):
        old_bodies, self.bodies = self.bodies, self.alloc(32)
        old_runtime, self.runtime = self.runtime, self.alloc(320)
        old_mapping, self.mapping = self.mapping, self.alloc(76)
        for dst, src, length in ((self.bodies, old_bodies, 24), (self.runtime, old_runtime, 240),
                                 (self.mapping, old_mapping, 72)):
            self.data[dst:dst + length] = self.data[src:src + length]
        self.pack(self.abc + 0x90, '<3Q', self.bodies, 4, 4)
        self.pack(self.file + 0x130, '<3Q', self.runtime, 4, 4)
        self.pack(self.abc + 0xa8, '<2Q', self.mapping, 19)
        self.pack(self.mapping + 72, '<I', 3)
        record = self.source + 0x520
        header = b''.join(map(u30, (18, 4, 4, 10, 11, len(LEAF_CODE))))
        body = header + LEAF_CODE + b'\0\0'
        self.data[record:record + len(body)] = body
        self.leaf_code = record + len(header)
        self.pack(self.bodies + 24, '<Q', record)
        self.pack(self.runtime + 248, '<Q', record + len(body))

    def sources(self):
        prior = read_focus_manager_current(self.read, build_id=BUILD_ID, module_base=self.base,
            abc_file=self.file, file_owner_slot=self.slot, method=self.method, root=self.root,
            root_owner_slot=self.root_slot, root_class='MainMenuApp')
        scope = self.inspect(prior)
        named = read_current_named_original_method(self, build_id=BUILD_ID, module_base=self.base,
            item=scope['current_focus'], expected_class=LEAF_CLASS, selector=SELECTOR)
        return scope, named

    def probe(self, sources=None, **kwargs):
        scope, named = self.sources() if sources is None else sources
        return read_current_input_method_link(self, focus_scope=scope, named_original=named, **kwargs)


class CurrentInputMethodLinkTests(unittest.TestCase):
    def test_matches_runtime_operand_pairs_and_reads_two_actual_leaf_slots(self):
        m = LinkMemory()
        r = m.probe()
        self.assertEqual(r['native_packet_id'], 5)
        self.assertTrue(r['caller_interface_qname_identity_verified'])
        self.assertEqual(r['caller_interface_qname']['namespace']['address'], hex(m.interface_ns))
        self.assertEqual(r['interface_binding']['row_address'], hex(m.leaf_rows))
        self.assertEqual(r['current_method_dispatch']['method_id'], 18)
        callback, skin = (r['fields'][key] for key in ('_handleInputFunc', '_skin'))
        self.assertEqual((callback['address'], skin['address']), (hex(m.callback_slot), hex(m.skin_slot)))
        self.assertEqual(callback['owner_slot'], hex(m.focus_slot))
        self.assertTrue(callback['raw_all_zero'])
        self.assertFalse(callback['as3_null_verified'])
        self.assertFalse(callback['callable_verified'])
        self.assertFalse(skin['raw_all_zero'])
        self.assertFalse(skin['target_followed'])
        self.assertIsNone(r['activation_available'])
        self.assertFalse(r['product_eligible'])
        self.assertTrue(r['caller_native_end_required'])
        self.assertLessEqual(r['additional_read_count'], 256)
        m.pack(m.callback_slot, '<Q', 0x12345678)
        callback = m.probe()['fields']['_handleInputFunc']
        self.assertFalse(callback['raw_all_zero'])
        self.assertFalse(callback['callable_verified'])

    def test_actual_ancestry_size_rechecks_every_exact_owner_key_uncached(self):
        m = LinkMemory(full_ancestry=True)
        sources = m.sources()
        calls, read = [], m.read

        def record(*key):
            calls.append(key)
            return read(*key)

        m.read = record
        r = m.probe(sources)
        self.assertEqual(r['interface_binding']['relative_index'], 100)
        self.assertEqual(r['interface_binding']['row_address'], hex(m.leaf_rows + 100 * 64))
        self.assertEqual(r['additional_read_count'], len(calls))
        count = len(calls) // 2
        first, recheck = calls[:count], calls[count:]
        self.assertEqual(len(set(first)), count)
        self.assertEqual(recheck, first[::-1])
        self.assertEqual(sum(key[2] == m.declaring + 0x38 and key[4] == 109 * 64
                             for key in first), 2)
        self.assertGreaterEqual(len({key[2] for key in first if key[:2] == (m.file, 8)}), 2)
        required = len(calls)
        self.assertEqual(m.probe(sources, max_reads=required)['additional_read_count'], required)
        with self.assertRaisesRegex(ValueError, 'focus_domain_read_limit'):
            m.probe(sources, max_reads=required - 1)

    def test_collection_cache_hit_still_checks_the_current_packet(self):
        read_keys = []
        open_packet = True

        def check():
            if not open_packet:
                raise ValueError('test_packet_changed')

        def read(*key):
            read_keys.append(key)
            return b'\0' * key[1]

        view = _LinkReads(read, 0x7ff700000000, 4, 1, current=check)
        key = (0x10000, 8, 0x10008, 0x10000, 8)
        view.read(*key)
        view.read(*key)
        self.assertEqual(read_keys, [key])
        open_packet = False
        with self.assertRaisesRegex(ValueError, 'test_packet_changed'):
            view.read(*key)
        self.assertEqual(read_keys, [key])

    def test_identical_text_is_insufficient_for_interface_or_field(self):
        for label in ('interface_namespace', 'callback_name', 'skin_storage'):
            with self.subTest(label=label):
                m = LinkMemory()
                scope, named = m.sources()
                if label == 'interface_namespace':
                    slot = m.nsmap + 16 + 40 * (_hash_namespace(43) & 127) + 32
                    m.pack(slot, '<Q', m.namespace(m.text('core.focus:IFocusElement', 31)))
                elif label == 'callback_name':
                    m.pack(m.names + 14 * 8, '<Q', m.text('_handleInputFunc', 14))
                else:
                    m.pack(m.leaf_rows + 128 + 16, '<I', 2 << 6)
                with self.assertRaisesRegex(ValueError, 'exact_slot_missing_or_storage_changed'):
                    m.probe((scope, named))

    def test_duplicate_exact_row_and_declaration_or_body_change_rejected(self):
        for label in ('duplicate', 'file', 'code', 'dispatch', 'caller', 'overlap'):
            with self.subTest(label=label):
                m = LinkMemory()
                sources = m.sources()
                if label == 'duplicate':
                    row = m.alloc(64)
                    m.data[row:row + 64] = m.data[m.leaf_rows + 64:m.leaf_rows + 128]
                    m.pack(m.focus_t + 0x38, '<2Q', row, 1)
                elif label == 'file':
                    m.pack(m.leaf_rows + 64 + 40, '<Q', 0)
                elif label == 'code':
                    m.pack(m.leaf_code, '<B', 0xd1)
                elif label == 'dispatch':
                    m.pack(m.leaf_values + 48, '<I', 17)
                elif label == 'overlap':
                    m.pack(m.leaf_rows + 128 + 20, '<i', 0x188)
                else:
                    caller = sources[0]['current_methods']['bubbleInputThroughFocusChain']
                    m.pack(int(caller['original_body']['code'], 16), '<B', 0xd1)
                with self.assertRaisesRegex(ValueError, 'ambiguous|file_disagrees|original_changed|dispatch_disagrees|slots_overlap'):
                    m.probe(sources)

    def test_fresh_focus_owner_recheck_and_budget(self):
        for label in ('focus', 'packet', 'slot_change', 'skin_change', 'ancestry_change', 'phase_change', 'budget'):
            with self.subTest(label=label):
                m = LinkMemory()
                sources = m.sources()
                read = m.read
                hits = 0
                if label == 'focus':
                    m.pack(m.focus_slot, '<Q', m.scope_s)
                elif label == 'packet':
                    m.session.packet_id += 1

                def changing(*args):
                    nonlocal hits
                    if args[:2] == (m.skin_slot, 8) and label == 'skin_change':
                        hits += 1
                        if hits == 2:
                            m.pack(m.skin_slot, '<Q', 0)
                    if args[:2] == (m.callback_slot, 32) and label != 'skin_change':
                        hits += 1
                        if label == 'ancestry_change':
                            m.pack(m.focus_t + 0x30, '<Q', 0)
                        if label == 'slot_change' and hits == 2:
                            m.pack(m.callback_slot, '<Q', 1)
                        if label == 'phase_change':
                            m.phase = 'discovery'
                    return read(*args)

                m.read = changing
                with self.assertRaisesRegex(ValueError, 'owner|producer_results|changed|uncached|read_limit'):
                    m.probe(sources, **({'max_reads': 10} if label == 'budget' else {}))


if __name__ == '__main__':
    unittest.main()
