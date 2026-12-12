"""Invented native memory, using the real SlotInfo parser and plain fence."""
import copy
import json
import struct
from types import SimpleNamespace
import unittest

from native.as3_catalog import BUILD_ID, catalog_slots, qualified_class_name
from native.current_read_fence import CurrentReadFence
from native.menu_watch_probe import Limits
from native.module_watch import ModuleWatchReads
from native.test_current_read_fence import Session, make_home


def counter(raw, value):
    return raw[:24] + struct.pack('<I', value) + raw[28:]


def flip(raw, offset):
    return raw[:offset] + bytes([raw[offset] ^ 1]) + raw[offset + 1:]


def make(*, node_count=1, aliases=2, storage_kind=11, value_alias=False, shift=0, literal=None):
    session = Session()
    session.heap, session.modules, session.objects = {}, {(0, 8): b'module01'}, {}
    instance, traits, display = 0x30000 + shift, 0x40000 + shift, 0x50000 + shift
    owner_slot, array = 0x60000 + shift, 0x70000 + shift
    data_offset = 0x90
    rows = []
    name_keys, char_keys = [], []
    for n in range(node_count):
        node, chars = 0x80000 + shift + n*0x100, 0x90000 + shift + n*0x100
        value = literal if literal is not None else f'method{n}'.encode('ascii')
        raw = struct.pack('<Q16sIII4s', chars, b'\0'*16, 257, 0x1a2b3c, len(value), b'\0'*4)
        for _ in range(aliases):
            slot = array + 64*len(rows)
            rows.append(struct.pack('<QqIiQ32s', node, -1, storage_kind << 6, 1, 0, b'\0'*32))
            key = (node, 40, slot, node, 40)
            session.heap[key] = raw
            name_keys.append(key)
        key = (chars, len(value), node, chars, len(value))
        session.heap[key] = value
        char_keys.append(key)
    if value_alias:
        node = name_keys[0][0]
        rows.append(struct.pack('<QqIiQ32s', 0, -1, 9 << 6, data_offset, 0, b'\0'*32))
        session.heap[(instance + data_offset, 8, owner_slot, instance, 65536)] = struct.pack('<Q', node)
        session.heap[(node, 40, instance + data_offset, node, 40)] = session.heap[name_keys[0]]
    session.heap.update({
        (instance + 0x28, 8, owner_slot, instance, 65536): struct.pack('<Q', traits),
        (traits, 8, instance + 0x28, traits, 0x48): struct.pack('<Q', session.module_base + 0x04dfc0b0),
        (traits + 0x28, 32, instance + 0x28, traits, 0x48): struct.pack('<4Q', 0, 0, array, len(rows)),
        (array, 64*len(rows), traits + 0x38, array, 64*len(rows)): b''.join(rows),
    })
    catalog = catalog_slots(lambda *key: session.heap[key], build_id=BUILD_ID, instance=instance,
                            instance_owner_slot=owner_slot, traits=traits, include_methods=True,
                            read_values=value_alias)
    io = ModuleWatchReads(session, Limits(max_seconds=2))
    io.saved, io.modules, io.objects = map(copy.deepcopy, (session.heap, session.modules, session.objects))
    io.module_packet_id = 20
    io.count = len(io.saved) + len(io.modules)
    root = {'as3': hex(instance), 'traits': hex(traits), 'display': hex(display)}
    candidate = {'chain': [], 'root': root, 'details': {'menu_state': 'supported_home',
        'input_route': {'chain': [], 'root_methods': {**root, 'catalog': catalog}}}}
    result = {'kind': 'addressless_registered_ui_research', 'complete': True,
        'build_id': BUILD_ID, 'product_eligible': False, 'candidate_count': 1,
        'request_count': io.count, 'game': dict(session.game),
        'module_base': hex(session.module_base), 'candidates': [candidate],
        'packet_start': {'packet_id': 20, 'pending': True, 'validated': False},
        'packet_end': {'packet_id': 20, 'validated': True, 'pending': False,
            'commands': io.count, 'identity_and_file_verified_at_end': True,
            'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3'}}
    return session, io, result, name_keys, char_keys


def make_hmenu(*, literal=b'notificationIcon', aliases=1, storage_kind=3):
    session, io, cold, _, _ = make()
    _, skin_io, skin_cold, (first_name, *other_names), (characters,) = make(
        storage_kind=storage_kind, aliases=aliases, shift=0x400000, literal=literal)
    catalog = skin_cold['candidates'][0]['details']['input_route']['root_methods']['catalog']
    instance, traits = (int(catalog[field], 0) for field in ('instance', 'traits'))
    name_node, name_chars, uri_node, uri_chars, namespace = range(0x510000, 0x560000, 0x10000)
    name, uri = b'HMenuGlowButtonSkin', b'skins'
    skin_io.saved.update({
        (traits, 8, instance + 0x28, traits, 0xe8): struct.pack('<Q', session.module_base + 0x04dfc0b0),
        (traits + 0xd8, 16, instance + 0x28, traits, 0xe8): struct.pack('<2Q', namespace, name_node),
        (name_node, 40, traits + 0xe0, name_node, 40): struct.pack('<Q24xI4x', name_chars, len(name)),
        (name_chars, len(name), name_node, name_chars, len(name)): name,
        (namespace + 0x38, 8, traits + 0xd8, namespace, 0x40): struct.pack('<Q', uri_node),
        (uri_node, 8, namespace + 0x38, uri_node, 40): struct.pack('<Q', uri_chars),
        (uri_node + 0x20, 4, namespace + 0x38, uri_node, 40): struct.pack('<I', len(uri)),
        (uri_chars, len(uri), uri_node, uri_chars, len(uri)): uri,
    })
    session.heap.update(skin_io.saved)
    io.saved.update(skin_io.saved)
    io.count = len(io.saved) + len(io.modules)
    cold['request_count'] = cold['packet_end']['commands'] = io.count
    skin_class = qualified_class_name(lambda *key: io.saved[key], build_id=BUILD_ID,
        module_base=session.module_base, traits=traits, traits_owner_slot=instance + 0x28)
    candidate, = cold['candidates']
    candidate['root_class'] = 'MainMenuApp'
    row = {'as3': '0x15000', 'display': '0x16000', 'fields': {'_isFocused': {'value': True}}}
    skin = {'as3': row['as3'], 'display': row['display'], '_isFocused': True,
            'skin': hex(instance), 'skin_traits': hex(traits), 'skin_class': skin_class}
    candidate['details'].update(menu_state='supported_help', named_and_content_focus_agree=True,
        menu={'view_class': 'components.panels::HMenuPanel', 'chain': candidate['chain'],
              'focused_index_zero_based': 0}, named_focus={'current_focus': {'as3': row['as3']}},
        artifacts={'renderer-summary.json': {'focused_index_zero_based': 0, 'controls': [row]},
                   'skin-summary.json': {'controls': [skin], 'catalogs': {hex(traits): catalog}}})
    return session, io, cold, (first_name, *other_names), characters


class RootNameCounterFenceTests(unittest.TestCase):
    def test_verified_home_checks_late_positive_counts_and_aliases_per_pass(self):
        for late, error in (((257, 257), None), ((259, 259), None),
                            ((257, 259), 'root_method_name_counter_alias_disagrees'),
                            ((0, 0), 'dependency_bytes_changed'),
                            ((0x80000000, 0x80000000), 'dependency_bytes_changed'),
                            (('header', 257), 'dependency_bytes_changed'),
                            (('owner', 257), 'native_owner_anchor_changed'),
                            (('body', 257), 'dependency_bytes_changed'),
                            (('first_alias', 257), 'root_method_name_counter_alias_disagrees'),
                            (('end', 257), 'native_end_unvalidated')):
            with self.subTest(late=late):
                session, io, cold, names, chars = make()
                _, focus_io, focus_result, focus_key = make_home()
                candidate, = cold['candidates']
                focus_candidate, = focus_result['candidates']
                candidate.update(root_class=focus_candidate['root_class'],
                                 target_mask_and_gate_pass=focus_candidate['target_mask_and_gate_pass'])
                candidate['details'].update(focus_candidate['details'])
                session.heap[focus_key] = io.saved[focus_key] = focus_io.saved[focus_key]
                io.count += 1
                cold['request_count'] = cold['packet_end']['commands'] = io.count
                plan = CurrentReadFence(io, cold)
                self.assertEqual(set(plan._name_counters), set(names))
                self.assertIsNotNone(plan._home_focus_read)
                for key in names:
                    session.heap[key] = counter(session.heap[key], 258)
                if late[0] == 'body':
                    session.heap[chars[0]] = flip(session.heap[chars[0]], 0)
                if late[0] == 'first_alias':
                    session.heap[names[0]] = counter(session.heap[names[0]], 259)
                if late[0] == 'end':
                    session.bad_end = True
                read = session.read
                seen = set()
                late_values = dict(zip(names, late))

                def current(*key):
                    value = read(*key)
                    if key in late_values and key in seen:
                        sample = late_values[key]
                        if sample == 'owner':
                            raise ValueError('native_owner_anchor_changed')
                        if sample == 'header':
                            return flip(value, 28)
                        if sample == 'end':
                            sample = 257
                        return counter(value, sample)
                    seen.add(key)
                    return value

                session.read = current
                if error:
                    self.assert_rejected(session, plan, error, ended=late[0] == 'end')
                else:
                    actual = plan.check(session)
                    self.assertTrue(actual['complete'], actual.get('error'))
                    self.assertTrue(actual['all_non_counter_structural_bytes_equal'])
                    self.assertFalse(actual['all_structural_dependency_bytes_equal'])
                    self.assertEqual(actual['root_method_name_counter_rechecked_owners'], len(names))
                    self.assertEqual(session.calls[-3:], [('read', *key) for key in reversed(names)] + [('end',)])

    def test_changed_counter_keeps_every_owner_and_checks_late_before_end(self):
        for new in (258, 256):
            with self.subTest(new=new):
                session, io, cold, names, _ = make()
                plan = CurrentReadFence(io, cold)
                self.assertEqual(set(plan._name_counters), set(names))
                for key in names:
                    session.heap[key] = counter(session.heap[key], new)
                before = dict(io.saved)
                event = []
                actual = plan.check(session, emit=event.append)
                self.assertTrue(actual['complete'], actual.get('error'))
                self.assertFalse(actual['product_eligible'])
                self.assertFalse(actual['all_original_dependency_bytes_equal'])
                self.assertFalse(actual['all_structural_dependency_bytes_equal'])
                self.assertTrue(actual['all_non_counter_structural_bytes_equal'])
                self.assertEqual(actual['root_method_name_counter_changed_nodes'], 1)
                self.assertEqual(actual['root_method_name_counter_rechecked_owners'], 2)
                self.assertEqual(actual['request_count'], plan.request_count + 2)
                self.assertEqual(actual['checked_bytes'], plan.byte_count + 80)
                self.assertEqual(session.calls[-3:], [('read', *k) for k in reversed(names)] + [('end',)])
                self.assertEqual(session.calls[0], ('begin', plan.request_count + 2, 750))
                self.assertEqual(io.saved, before)
                self.assertEqual([e['request'] for e in event if e.get('phase') and e['event'] == 'attempt'],
                                 [list(k) for k in reversed(names)])

    def test_unchanged_counter_requires_no_extra_read(self):
        session, io, cold, _, _ = make()
        plan = CurrentReadFence(io, cold)
        actual = plan.check(session)
        self.assertTrue(actual['complete'])
        self.assertTrue(actual['all_original_dependency_bytes_equal'])
        self.assertEqual(actual['root_method_name_counter_rechecked_owners'], 0)
        self.assertEqual(actual['request_count'], plan.request_count)

    def assert_rejected(self, session, plan, reason, *, ended=False):
        actual = plan.check(session)
        self.assertFalse(actual['complete'])
        self.assertIn(reason, actual['error']['message'])
        self.assertTrue(actual['plan_retired'])
        self.assertEqual(('end',) in session.calls, ended)
        self.assertNotIn('all_non_counter_structural_bytes_equal', actual)
        self.assertNotIn('validation_completed_monotonic', actual)

    def test_all_other_header_fields_and_string_bytes_remain_exact(self):
        for off in (0, 8, 16, 23, 28, 32, 36, 39, 'chars'):
            with self.subTest(off=off):
                session, io, cold, names, chars = make()
                plan = CurrentReadFence(io, cold)
                key = chars[0] if off == 'chars' else names[0]
                session.heap[key] = flip(session.heap[key], 0 if off == 'chars' else off)
                self.assert_rejected(session, plan, 'dependency_bytes_changed')

    def test_row_metadata_and_namespace_pointer_remain_exact(self):
        for offset in (0, 8, 16, 24, 40):
            with self.subTest(offset=offset):
                session, io, cold, _, _ = make()
                plan = CurrentReadFence(io, cold)
                key = next(k for k in session.heap if k[1] == 128)
                session.heap[key] = flip(session.heap[key], offset)
                self.assert_rejected(session, plan, 'dependency_bytes_changed')

    def test_live_counter_cannot_be_zero_or_signed_sentinel(self):
        for value in (0, 0x80000000, 0xffffffff):
            with self.subTest(value=value):
                session, io, cold, names, _ = make()
                plan = CurrentReadFence(io, cold)
                for key in names:
                    session.heap[key] = counter(session.heap[key], value)
                self.assert_rejected(session, plan, 'dependency_bytes_changed')

    def test_same_node_alias_values_cannot_disagree(self):
        session, io, cold, names, _ = make()
        plan = CurrentReadFence(io, cold)
        session.heap[names[0]] = counter(session.heap[names[0]], 258)
        self.assert_rejected(session, plan, 'root_method_name_counter_alias_disagrees')

    def test_native_owner_and_current_late_values_are_checked_again(self):
        for drift in ('owner', 'counter'):
            with self.subTest(drift=drift):
                session, io, cold, names, _ = make()
                plan = CurrentReadFence(io, cold)
                for key in names:
                    session.heap[key] = counter(session.heap[key], 258)
                read = session.read
                seen = set()

                def current(*key):
                    if key in names and key in seen:
                        if drift == 'owner':
                            raise ValueError('native_owner_anchor_changed')
                        return counter(read(*key), 259)
                    seen.add(key)
                    return read(*key)

                session.read = current
                self.assert_rejected(session, plan,
                    'native_owner_anchor_changed' if drift == 'owner' else 'dependency_bytes_changed')

    def test_validated_end_deadline_and_reader_identity_are_required(self):
        for change in ('end', 'late', 'reader'):
            with self.subTest(change=change):
                session, io, cold, names, _ = make()
                now = [1.0]
                plan = CurrentReadFence(io, cold, clock=lambda: now[0])
                for key in names:
                    session.heap[key] = counter(session.heap[key], 258)
                if change == 'end':
                    session.bad_end = True
                    self.assert_rejected(session, plan, 'native_end_unvalidated', ended=True)
                elif change == 'late':
                    session.after_read = lambda: now.__setitem__(0, 1.75)
                    self.assert_rejected(session, plan, 'validation_deadline')
                else:
                    self.assert_rejected(Session(), plan, 'reader_or_process_context_changed')
                    self.assertFalse(session.calls)

    def test_more_changed_owners_than_budget_cannot_issue_end(self):
        session, io, cold, names, _ = make(node_count=17, aliases=1)
        plan = CurrentReadFence(io, cold)
        self.assertEqual(len(plan._name_counters), 17)
        for key in names:
            session.heap[key] = counter(session.heap[key], 258)
        self.assert_rejected(session, plan, 'root_method_name_counter_recheck_budget')
        self.assertEqual(session.calls[0], ('begin', plan.request_count + 16, 750))

    def test_unknown_value_and_nonmethod_aliases_stay_fixed(self):
        for options in ({'storage_kind': 5}, {'value_alias': True}):
            with self.subTest(options=options):
                session, io, cold, names, _ = make(**options)
                plan = CurrentReadFence(io, cold)
                self.assertFalse(plan._name_counters)
                for key in names:
                    session.heap[key] = counter(session.heap[key], 258)
                self.assert_rejected(session, plan, 'dependency_bytes_changed')

    def test_exact_heap_owner_and_object_overlaps_stay_fixed(self):
        for which in ('heap', 'owner', 'object'):
            with self.subTest(which=which):
                session, io, cold, names, _ = make()
                node = names[0][0]
                if which == 'heap':
                    key = (node + 24, 4, 0x63000, node, 40)
                    io.saved[key] = session.heap[key] = struct.pack('<I', 257)
                elif which == 'owner':
                    key = (0x63400, 8, node + 24, 0x63400, 8)
                    io.saved[key] = session.heap[key] = b'12345678'
                else:
                    key = (node + 16, 10, ((8, 4),))
                    io.objects[key] = session.objects[key] = {(8, 4): struct.pack('<I', 257)}
                plan = CurrentReadFence(io, cold)
                self.assertFalse(plan._name_counters)
                session.heap[names[0]] = counter(session.heap[names[0]], 258)
                self.assert_rejected(session, plan, 'dependency_bytes_changed')

    def test_json_report_alone_stale_packet_and_wrong_raw_catalog_cannot_issue_role(self):
        for which in ('json', 'packet', 'row', 'untyped'):
            with self.subTest(which=which):
                session, io, cold, names, _ = make()
                if which == 'json':
                    io = SimpleNamespace(**vars(io))
                    cold = json.loads(json.dumps(cold))
                elif which == 'packet':
                    io.module_packet_id += 1
                elif which == 'row':
                    rows = cold['candidates'][0]['details']['input_route']['root_methods']['catalog']['containers'][0]['slots']
                    rows[0]['name'] = 'forged'
                else:
                    key = next(k for k in io.saved if k[:2] == (0x40000, 8))
                    io.saved[key] = session.heap[key] = b'not-type'
                plan = CurrentReadFence(io, cold)
                self.assertFalse(plan._name_counters)
                session.heap[names[0]] = counter(session.heap[names[0]], 258)
                self.assert_rejected(session, plan, 'dependency_bytes_changed')

    def test_selected_hmenu_name_counter_is_checked_late_on_the_initial_fence(self):
        session, io, cold, (name,), _ = make_hmenu()
        plan = CurrentReadFence(io, cold)
        self.assertEqual(dict(plan._hmenu_skin_name_counters), {name: name[0]})
        session.heap[name] = counter(session.heap[name], 256)
        events = []
        result = plan.check(session, emit=events.append)
        self.assertTrue(result['complete'], result.get('error'))
        self.assertFalse(result['all_original_dependency_bytes_equal'])
        self.assertTrue(result['all_non_counter_structural_bytes_equal'])
        self.assertEqual(result['root_method_name_counter_changed_nodes'], 0)
        self.assertEqual(result['hmenu_skin_name_counter_changed_nodes'], 1)
        self.assertEqual(result['hmenu_skin_name_counter_rechecked_owners'], 1)
        self.assertEqual(session.calls[-2:], [('read', *name), ('end',)])
        self.assertEqual([e['request'] for e in events if e.get('phase') == 'hmenu_skin_name_counter_recheck'
                          and e['event'] == 'attempt'], [list(name)])
        session.calls.clear()
        self.assert_rejected(session, plan, 'dependency_bytes_changed')

    def test_other_hmenu_names_kinds_or_unclassified_owners_remain_exact(self):
        for options in ({'literal': b'otherIcon'}, {'storage_kind': 5}, {'aliases': 2}):
            with self.subTest(options=options):
                session, io, cold, names, _ = make_hmenu(**options)
                plan = CurrentReadFence(io, cold)
                self.assertFalse(plan._hmenu_skin_name_counters)
                for name in names:
                    session.heap[name] = counter(session.heap[name], 256)
                self.assert_rejected(session, plan, 'dependency_bytes_changed')

    def test_hmenu_counter_keeps_bytes_ownership_and_late_value_checks(self):
        for failure in ('outside_counter', 'body', 'zero', 'owner', 'late'):
            with self.subTest(failure=failure):
                session, io, cold, (name,), body = make_hmenu()
                plan = CurrentReadFence(io, cold)
                self.assertTrue(plan._hmenu_skin_name_counters)
                session.heap[name] = counter(session.heap[name], 0 if failure == 'zero' else 256)
                if failure == 'outside_counter':
                    session.heap[name] = flip(session.heap[name], 28)
                if failure == 'body':
                    session.heap[body] = flip(session.heap[body], 0)
                if failure in ('owner', 'late'):
                    original = session.read
                    seen = False

                    def read(*key):
                        nonlocal seen
                        if key == name:
                            if seen and failure == 'owner':
                                raise ValueError('native_owner_anchor_changed')
                            if seen:
                                return counter(original(*key), 255)
                            seen = True
                        return original(*key)

                    session.read = read
                reason = 'native_owner_anchor_changed' if failure == 'owner' else 'dependency_bytes_changed'
                self.assert_rejected(session, plan, reason)
