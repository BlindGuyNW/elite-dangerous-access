import struct
import unittest

from native.current_menu_probe import Limits
from native.current_read_fence import CurrentReadFence
from native.module_watch import ModuleWatchReads
from native.test_current_read_fence import make_home
from native.ui_scheduler_registry import BUILD_ID, DESCRIPTOR_RVA, REGISTRY_LOCKS_REQUEST, REGISTRY_RVA, _lock


def make_registry():
    session, source, result, _ = make_home()
    io = ModuleWatchReads(session, Limits())
    io.saved, io.modules, io.objects = source.saved, source.modules, source.objects
    io.count, io.module_packet_id = source.count, 1
    result['packet_start'] = {'packet_id': 1, 'pending': True, 'validated': False}
    result['packet_end'].update(identity_and_file_verified_at_end=True, commands=io.count,
                                mapping_validation='packet_observed_pages_initial_ranges_and_end_v3')
    record, pair_array, group_row, vector, handle = 0x70000, 0x80000, 0x90000, 0xa0000, 0xb0000
    descriptor = session.module_base + DESCRIPTOR_RVA
    key = (record + 4, 0x4c, pair_array + 8, record, 0x50)
    raw = struct.pack('<i2Q3Q3Q2I', 1, descriptor, session.module_base + REGISTRY_RVA + 0x68,
                      0, 0, 0, 1, 1, vector, 0, 0)
    io.saved.update({key: raw,
                     (pair_array, 16, group_row + 0x20, pair_array, 16): struct.pack('<2Q', descriptor, record),
                     (vector, 8, record + 0x40, vector, 8): struct.pack('<Q', handle)})
    session.heap.update(io.saved)
    result['candidates'][0]['chain'] = {'manager': '0xc0000'}
    record_identity = {'record': hex(record), 'record_owner_slot': hex(pair_array + 8), 'group_id': 1}
    result['registry'] = {'kind': 'ui_scheduler_components_candidate', 'build_id': BUILD_ID,
        'module_base': hex(session.module_base), 'registry_rva': hex(REGISTRY_RVA),
        'descriptor_rva': hex(DESCRIPTOR_RVA), 'all_group_pair_tables_read': True,
        'dependency_recheck': {'complete': True, 'uncached_callbacks_required': True},
        'groups': [{'group_id': 1, 'pair_array': hex(pair_array), 'pair_count': 1, 'row_address': hex(group_row)}],
        'records': [{**record_identity, 'locks': {'pending': _lock(0, 'pending', readers_allowed=False),
                                                'dispatch': _lock(0, 'dispatch', readers_allowed=True)},
                     'vectors': {'pending': {'capacity': 0, 'count': 0, 'address': '0x0',
                                             'owner_slot': hex(record + 0x28)},
                                 'dispatch': {'capacity': 1, 'count': 1, 'address': hex(vector),
                                              'owner_slot': hex(record + 0x40),
                                              'entries': [{'component_type_verified': True}]}}}],
        'components': [{**record_identity, 'manager': '0xc0000', 'registration_state': 'dispatch',
                        'dispatch_membership_verified': True, 'component_type_and_manager_backlinks_verified': True,
                        'vector_index': 0, 'handle_address': hex(handle), 'handle_owner_slot': hex(vector)}]}
    native_begin, native_end = session.begin, session.end

    def begin(count, ms):
        return {**native_begin(count, ms), 'max_commands': count, 'max_elapsed_ms': ms,
                'mapping_validation': 'packet_observed_pages_ranges_end_pending_v3'}

    def end():
        receipt = native_end()
        packet, command = receipt['packet_id'], session.command_id
        return {**receipt, 'command_id': command, 'first_command_id': packet + 1,
                'last_command_id': command - 1, 'commands': command - packet - 1,
                'mapping_validation': 'packet_observed_pages_initial_ranges_and_end_v3',
                'anchor_validation': 'per_request_and_end', 'identity_and_file_verified_at_end': True}

    session.begin, session.end = begin, end
    return session, io, result, key


def add_module_lock(session, io, report):
    session.module_size = 0x0640c000
    io.modules[REGISTRY_LOCKS_REQUEST] = session.modules[REGISTRY_LOCKS_REQUEST] = b'\0' * 8
    report['registry']['locks'] = {'registry_fast': _lock(0, 'registry_fast', readers_allowed=True),
                                   'registry_slow': _lock(0, 'registry_slow', readers_allowed=False)}


class TrainingRegistryTests(unittest.TestCase):
    def test_only_qualified_training_drops_low_reader_bytes_and_requires_native_end(self):
        for scope, change in (('supported_session_action', 'low_readers'),
                              *((('supported_session_list', change) for change in
                                 ('low_readers', 'writer', 'upper_readers', 'slow', 'owner', 'alias', 'native_end'))),
                              ('supported_help', 'low_readers')):
            with self.subTest(scope=scope, change=change):
                session, io, report, _ = make_registry()
                add_module_lock(session, io, report)
                full = REGISTRY_LOCKS_REQUEST
                control = (full[0] + 3, 5)
                report['candidates'][0]['details']['menu_state'] = scope
                fast, slow = {'low_readers': (1, 0), 'writer': (1 << 28, 0),
                              'upper_readers': (1 << 24, 0), 'slow': (0, 1)}.get(change, (0, 0))
                session.modules[full] = struct.pack('<2I', fast, slow)
                if change == 'owner':
                    report['registry']['components'][0]['dispatch_membership_verified'] = False
                if change == 'alias':
                    io.modules[(full[0], 1)] = bytes(1)
                if change == 'native_end':
                    native_end = session.end
                    session.end = lambda: dict(native_end(), commands=1)
                native_read = session.module_read

                def read(*key):
                    if key == full and change == 'low_readers':
                        raise ValueError('unstable_double_read')
                    return native_read(*key)

                session.module_read = read
                plan = CurrentReadFence(io, report)
                checked = plan.check(session)
                if change in ('owner', 'alias') or scope == 'supported_help':
                    self.assertIsNone(plan._training_registry_lock)
                    self.assertNotIn('training_registry_lock_reader_contract', checked)
                elif change == 'low_readers':
                    self.assertTrue(checked['complete'], checked.get('error'))
                    self.assertTrue(checked['packet_end']['validated'])
                    self.assertEqual(checked['packet_end']['commands'], plan.request_count)
                    self.assertEqual(checked['checked_bytes'], plan.byte_count - 3)
                    self.assertFalse(checked['all_structural_dependency_bytes_equal'])
                    self.assertIn(('module', *control), session.calls)
                    self.assertNotIn(('module', *full), session.calls)
                else:
                    self.assertFalse(checked['complete'])
                    self.assertTrue(checked['plan_retired'])
                    self.assertIn(('module', *control), session.calls)


class HomeDispatchRegistryTests(unittest.TestCase):
    def test_the_same_owned_record_can_enroll_for_the_supported_card_panel(self):
        for alteration in (None, 'unexpected_view', 'focus_unverified', 'missing_dispatch_owner', 'alias'):
            with self.subTest(alteration=alteration):
                _session, io, result, key = make_registry()
                details = result['candidates'][0]['details']
                details['menu_state'] = 'supported_help'
                if alteration == 'unexpected_view':
                    details['menu_state'] = 'supported_options'
                elif alteration == 'focus_unverified':
                    details['named_and_content_focus_agree'] = False
                elif alteration == 'missing_dispatch_owner':
                    result['registry']['components'][0]['dispatch_membership_verified'] = False
                elif alteration == 'alias':
                    io.saved[(key[3] + 0x4c, 4, 0xd0000, key[3], 0x50)] = b'\0' * 4
                plan = CurrentReadFence(io, result)
                self.assertIsNone(plan._home_dispatch_record)
                if alteration is None:
                    self.assertEqual(plan._hmenu_dispatch_record, ('read', key, io.saved[key], 0x4c))
                else:
                    self.assertIsNone(plan._hmenu_dispatch_record)

    def test_unlocked_readers_are_checked_again_at_the_original_owner(self):
        for late_count in (0, 1, 2):
            with self.subTest(late_count=late_count):
                session, io, result, key = make_registry()
                plan = CurrentReadFence(io, result)
                self.assertIsNotNone(plan._home_dispatch_record)
                raw = io.saved[key]
                values = iter((1, late_count))
                native_read = session.read

                def read(*request):
                    if request == key:
                        session.heap[key] = raw[:-4] + struct.pack('<I', next(values))
                    return native_read(*request)

                session.read = read
                events = []
                checked = plan.check(session, emit=events.append, _early_home_focus=True)
                self.assertTrue(checked['complete'], checked.get('error'))
                self.assertTrue(checked['home_scheduler_dispatch_reader_rechecked'])
                self.assertFalse(checked['all_original_dependency_bytes_equal'])
                late_reads = [row for row in events if row.get('phase') == 'home_scheduler_dispatch_reader_late_recheck']
                self.assertEqual([(row['request'], row['event']) for row in late_reads],
                                 [(list(key), 'attempt'), (list(key), 'completed')])
                self.assertEqual(checked['request_count'], plan.request_count + 2)
                self.assertEqual(checked['checked_bytes'], plan.byte_count + 8 + key[1])
                self.assertEqual(session.calls[-1], ('end',))

    def test_pending_writer_and_vector_changes_are_rejected_in_both_samples(self):
        for offset, change in ((0x44, 1), (0x48, 1 << 28), (0x34, 0x1234)):
            for late in (False, True):
                with self.subTest(offset=offset, late=late):
                    session, io, result, key = make_registry()
                    plan = CurrentReadFence(io, result)
                    raw = io.saved[key]
                    changed = bytearray(raw)
                    struct.pack_into('<I', changed, offset, change)
                    values = iter((raw[:-4] + b'\1\0\0\0', bytes(changed)) if late else (bytes(changed),))
                    native_read = session.read

                    def read(*request):
                        if request == key:
                            session.heap[key] = next(values)
                        return native_read(*request)

                    session.read = read
                    checked = plan.check(session, _early_home_focus=True)
                    self.assertFalse(checked['complete'])
                    self.assertTrue(checked['plan_retired'])
                    self.assertEqual(checked['error']['message'], 'current_read_fence_dependency_bytes_changed')
                    self.assertNotIn(('end',), session.calls)

    def test_only_exact_home_role_and_unaliased_ledger_may_enroll(self):
        for alteration in ('other_screen', 'other_role', 'other_owner', 'source', 'alias', 'slot_alias',
                           'object_alias', 'module_alias', 'bad_end'):
            with self.subTest(alteration=alteration):
                session, io, result, key = make_registry()
                registry = result['registry']
                if alteration == 'other_screen':
                    result['candidates'][0]['details']['menu_state'] = 'supported_help'
                elif alteration == 'other_role':
                    registry['components'][0]['registration_state'] = 'pending'
                elif alteration == 'other_owner':
                    registry['components'][0]['record_owner_slot'] = registry['records'][0]['record_owner_slot'] = '0x80018'
                elif alteration == 'source':
                    io.saved[key] = io.saved[key][:-4] + b'\1\0\0\0'
                elif alteration == 'alias':
                    io.saved[(key[3] + 0x4c, 4, 0xd0000, key[3], 0x50)] = b'\0' * 4
                elif alteration == 'slot_alias':
                    io.saved[(0xd0000, 4, key[3] + 0x48, 0xd0000, 4)] = b'\0' * 4
                elif alteration == 'object_alias':
                    io.objects[(key[3] + 0x48, 0x6000, ((16, 1),))] = {(16, 1): b'\0'}
                elif alteration == 'module_alias':
                    session.module_base, session.module_size = 0x10000, 0xa0000
                    result['module_base'] = registry['module_base'] = hex(session.module_base)
                    record = io.saved[key]
                    changed = struct.pack('<i2Q', 1, session.module_base + DESCRIPTOR_RVA,
                                          session.module_base + REGISTRY_RVA + 0x68) + record[20:]
                    io.saved[key] = changed
                    pair_key = next(key for key in io.saved if key[0] == 0x80000)
                    io.saved[pair_key] = struct.pack('<2Q', session.module_base + DESCRIPTOR_RVA, key[3])
                    io.modules[(key[3] + 0x4c - session.module_base, 4)] = b'\0' * 4
                else:
                    result['packet_end']['identity_and_file_verified_at_end'] = False
                self.assertIsNone(CurrentReadFence(io, result)._home_dispatch_record)

    def test_current_native_end_is_mandatory_after_reader_change(self):
        for field, bad in (('identity_and_file_verified_at_end', False), ('commands', 1), ('last_command_id', 1)):
            with self.subTest(field=field):
                session, io, result, key = make_registry()
                plan = CurrentReadFence(io, result)
                session.heap[key] = io.saved[key][:-4] + b'\1\0\0\0'
                native_end = session.end
                session.end = lambda: {**native_end(), field: bad}
                checked = plan.check(session, _early_home_focus=True)
                self.assertFalse(checked['complete'])
                self.assertTrue(checked['plan_retired'])
                self.assertNotIn('home_scheduler_dispatch_reader_rechecked', checked)

    def test_other_current_owner_is_never_used_as_a_fallback(self):
        session, io, result, key = make_registry()
        plan = CurrentReadFence(io, result)
        value = session.heap.pop(key)
        session.heap[key[:2] + (key[2] + 16,) + key[3:]] = value
        checked = plan.check(session, _early_home_focus=True)
        self.assertFalse(checked['complete'])
        self.assertIn(('read', *key), session.calls)
        self.assertNotIn(('end',), session.calls)

    def test_module_fast_and_heap_dispatch_readers_are_checked_independently(self):
        session, io, result, key = make_registry()
        add_module_lock(session, io, result)
        plan = CurrentReadFence(io, result)
        session.heap[key] = io.saved[key][:-4] + b'\1\0\0\0'
        session.modules[REGISTRY_LOCKS_REQUEST] = struct.pack('<2I', 2, 0)
        events = []
        checked = plan.check(session, emit=events.append, _early_home_focus=True)
        self.assertTrue(checked['complete'], checked.get('error'))
        self.assertTrue(checked['home_scheduler_registry_fast_reader_rechecked'])
        self.assertTrue(checked['home_scheduler_dispatch_reader_rechecked'])
        self.assertEqual(checked['request_count'], plan.request_count + 3)
        self.assertEqual(checked['checked_bytes'], plan.byte_count + 8 + key[1] + 8)
        self.assertEqual(session.calls[-3:], [('read', *key), ('module', *REGISTRY_LOCKS_REQUEST), ('end',)])

    def test_module_writer_or_slow_reader_rejected_first_or_late(self):
        for pair in ((1 << 28, 0), (0, 1)):
            for late in (False, True):
                with self.subTest(pair=pair, late=late):
                    session, io, result, _ = make_registry()
                    add_module_lock(session, io, result)
                    plan = CurrentReadFence(io, result)
                    invalid = struct.pack('<2I', *pair)
                    values = iter((struct.pack('<2I', 1, 0), invalid) if late else (invalid,))
                    native_module = session.module_read

                    def module_read(*args):
                        if args == REGISTRY_LOCKS_REQUEST:
                            session.modules[args] = next(values)
                        return native_module(*args)

                    session.module_read = module_read
                    checked = plan.check(session, _early_home_focus=True)
                    self.assertFalse(checked['complete'])
                    self.assertTrue(checked['plan_retired'])
                    self.assertNotIn(('end',), session.calls)

    def test_module_aliases_keep_exact_comparisons(self):
        for storage in ('object', 'heap', 'module'):
            with self.subTest(storage=storage):
                session, io, result, _ = make_registry()
                add_module_lock(session, io, result)
                rva = REGISTRY_LOCKS_REQUEST[0]
                absolute = session.module_base + rva
                if storage == 'object':
                    io.objects[(absolute, 0x1000, ((16, 1),))] = {(16, 1): b'\0'}
                elif storage == 'heap':
                    io.saved[(absolute, 4, 0xd0000, absolute, 4)] = b'\0' * 4
                else:
                    io.modules[(rva, 4)] = b'\0' * 4
                self.assertIsNone(CurrentReadFence(io, result)._home_registry_fast_lock)
