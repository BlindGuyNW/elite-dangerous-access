"""Research-only provider mapping with owned synthetic storage and ABI negatives."""
from copy import deepcopy
from hashlib import sha256
import struct
import unittest
from unittest.mock import Mock, patch


from native import current_training_list_impl as training
from native.test_current_training_list_impl import Memory


def value(pointer, flags=0xc):
    return struct.pack('<I12xQ8x', flags, pointer)


def visible_rows(models):
    return {'rows': [{'data': {'read_tuple': (0xa000 + i * 32, 32, 1, 2, 40),
                               'raw_hex': value(pointer).hex()}}
                     for i, pointer in enumerate(models)]}


class ArrayFixture(Memory):
    """Invented Array heap, MethodTable, and module responses."""
    def __init__(self):
        super().__init__()
        self.vtable = 0x4df97a0
        profile = training.CONTAINERS[self.vtable]
        (_, traits_vtable, _, member, thunk, cell, length_target, index_target,
         length_offset, data_offset, _, windows) = profile
        self.array = self.alloc(0x88)
        self.dense = self.alloc(96)
        self.anchor = self.alloc(8)
        self.pack(self.anchor, '<Q', self.array)
        self.pack(self.array, '<Q', self.base + self.vtable)
        self.pack(self.array + length_offset, '<I', 3)
        self.pack(self.array + data_offset, '<2Q', self.dense, 3)
        self.traits = self.make_traits('fixture::Array', [('length', 12, 1)])
        self.pack(self.array + 0x28, '<Q', self.traits)
        self.pack(self.traits, '<Q', self.base + traits_vtable)
        rows = struct.unpack_from('<Q', self.data, self.traits + 0x38)[0]
        self.pack(rows + 24, '<Q', self.public_ns)
        self.pack(rows + 40, '<Q', 0)
        node = struct.unpack_from('<Q', self.data, rows)[0]
        self.qname = {'interned_name': {'node': hex(node)}, 'namespace': {'address': hex(self.public_ns)}}
        table, cells = self.alloc(24), self.alloc(64)
        self.pack(self.traits + 0xb8, '<Q', table)
        self.pack(table, '<3Q', self.traits, cells, 2)
        self.pack(cells + 32, '<I12xQ', 5, self.base + member)
        self.models = [self.alloc(48) for _ in range(3)]
        self.data[self.dense:self.dense + 96] = b''.join(map(value, self.models))
        # The code-window responses are invented. Only the digest list is
        # substituted, so the real decoder still checks each returned byte.
        samples = {rva: bytes((65 + index,)) * max(size, 24)
                   for index, (rva, size, _) in enumerate(windows)}
        self.code_sample_rva = windows[0][0]
        synthetic_windows = tuple((rva, size, sha256(samples[rva][:size]).hexdigest())
                                  for rva, size, _ in windows)
        self.profile = (*profile[:-1], synthetic_windows)
        self.modules = {**samples,
            self.vtable + 0x30: struct.pack('<Q', self.base + index_target),
            member: struct.pack('<3Q', self.base + thunk, 0, self.base + training.LENGTH_NAME),
            cell: struct.pack('<Qi', self.base + length_target, 0),
            training.LENGTH_NAME: b'length\0',
        }
        self.view = training._LinkReads(self.read, self.base, 2000, 3, current=lambda: None)

    def module_read(self, rva, size):
        return self.modules[rva][:size]

    def collect(self, declared=None):
        with patch.dict(training.CONTAINERS, {self.vtable: self.profile}):
            return training._selection_container(self.view, self.module_read, self.array, self.anchor,
                self.traits if declared is None else declared, self.qname, {'state': 'pending'}, objects=True)


class ProviderSelectionTests(unittest.TestCase):
    def test_provider_only_collects_the_singular_selection_method(self):
        traits, file, namespace = 0x1000, '0x2000', '0x3000'
        target = {'traits': traits, 'as3': 0x4000, 'catalog': {}}
        anchor = {'traits': hex(traits), 'abc_file': file}
        previous = {'getSelectedIndex': {'method': {'dispatch': {'declaration': anchor}}}}
        selection = {'qnames': {'getSelectedIndex': {'namespace': {'address': namespace}}}}

        def row(_view, _chain, _catalog, name, _kind):
            return {'name': name, 'slot_container': hex(traits + 0x28)}, {'address': namespace}

        with (patch.object(training, '_current_catalog_row', side_effect=row) as lookup,
              patch.object(training, '_dispatch', return_value=({}, {
                  'declaration': anchor, 'row_abc_file': file})) as dispatch,
              patch.object(training, '_original', return_value={
                  'original_body': {'header': {'code_length': 7}}})):
            args = (None, target, (), previous, selection, 50)
            baseline, baseline_budget = training._selection_route_methods(*args)
            self.assertEqual([call.args[3] for call in lookup.call_args_list],
                             ['getSelectedItem', 'getSelectedItems', 'setSelectedIndices'])
            self.assertEqual(baseline_budget, 29)
            lookup.reset_mock()
            provider, provider_budget = training._selection_route_methods(*args, provider_selection=True)
            self.assertEqual([call.args[3] for call in lookup.call_args_list], ['getSelectedItem'])
            self.assertEqual(provider['getSelectedItem'], baseline['getSelectedItem'])
            self.assertEqual(provider_budget, 43)
            for name in ('getSelectedItems', 'setSelectedIndices'):
                self.assertEqual(provider[name], {'state': 'not_requested_for_provider_selection'})
            dispatch.return_value[1]['row_abc_file'] = '0xdead'
            with self.assertRaisesRegex(ValueError, 'selection_route_method_declaration_disagrees'):
                training._selection_route_methods(*args, provider_selection=True)

    def test_extended_provider_budget_keeps_uncached_heap_and_module_reverse_pass(self):
        for enabled in (False, True):
            with self.subTest(provider_selection=enabled):
                fixture = ArrayFixture()
                requests = []
                heap_read, module_read = fixture.read, fixture.module_read
                probe = (fixture.array + 0x87, 1, fixture.anchor, fixture.array, 0x88)
                sample = (fixture.code_sample_rva, 1)

                def read(*key):
                    requests.append(('heap', key))
                    return heap_read(*key)

                def read_module(*key):
                    requests.append(('module', key))
                    return module_read(*key)

                def route(view, *_args, provider_selection, module):
                    self.assertIs(provider_selection, enabled)
                    self.assertEqual(view.maximum, 3000 if enabled else 2000)
                    view.read(*probe)
                    module(*sample)
                    return {'selected': None}

                collect_target = training._collect_target

                def with_selection(*args):
                    methods, _, budget = collect_target(*args)
                    return methods, {}, budget

                with (patch.object(fixture, 'read', side_effect=read),
                      patch.object(fixture, 'module_read', side_effect=read_module),
                      patch.object(training, '_collect_target', side_effect=with_selection),
                      patch.object(training, '_selection_route', side_effect=route)):
                    result = training.read_training_list_impl(fixture, fixture.vlist,
                        _visible_rows=[], _provider_selection=enabled)

                self.assertEqual(requests.count(('heap', probe)), 2)
                self.assertEqual(requests.count(('module', sample)), 2)
                self.assertEqual(requests[-1], ('module', sample))
                self.assertEqual(result['read_count'], len(requests))
                self.assertTrue(result['all_dependencies_rechecked'])
                self.assertFalse(result['native_end_verified'])
                self.assertFalse(result['product_eligible'])
                self.assertEqual(fixture.phase, 'discovery')

    def test_full_order_is_read_once_with_exact_owner_and_rechecked(self):
        m = ArrayFixture()
        source = m.collect()
        key = (m.dense, 96, m.array + 0x78, m.dense, 96)
        self.assertEqual(source['elements_read'], key)
        self.assertEqual(source['elements'], list(map(hex, m.models)))
        self.assertEqual(m.view.dependencies[key], b''.join(map(value, m.models)))
        visible = visible_rows([m.models[2], m.models[0], m.models[1]])
        mapped = training._map_source_rows(source, visible, {'length': 1, 'getter_result_candidate': 0})
        self.assertEqual(mapped, {'state': 'source_selected_visible_model_candidate', 'visible_source_indices': [2, 0, 1],
                                  'selected_source_index': 0, 'selected_visible_index_candidate': 1})
        m.view.finish()

    def test_changed_late_array_element_invalidates(self):
        m = ArrayFixture()
        m.collect()
        m.data[m.dense + 32:m.dense + 64] = value(m.models[0])
        with self.assertRaisesRegex(ValueError, 'focus_domain_bytes_changed'):
            m.view.finish()

    def test_incomplete_or_non_strong_storage_never_maps(self):
        for mode, state in (('sparse', 'source_array_not_fully_dense'),
                            ('weak', 'source_array_contains_unreviewed_value'),
                            ('foreign_type', 'selection_declared_type_not_bound_to_current_traits')):
            with self.subTest(mode=mode):
                m = ArrayFixture()
                if mode == 'sparse':
                    m.pack(m.array + 0x80, '<Q', 2)
                elif mode == 'weak':
                    m.pack(m.dense + 64, '<I', 0x20c)
                result = m.collect(m.traits + 8 if mode == 'foreign_type' else m.traits)
                self.assertEqual(result['state'], state)
                self.assertNotIn('elements', result)

        m = ArrayFixture()
        raw = m.modules[m.code_sample_rva]
        m.modules[m.code_sample_rva] = bytes((raw[0] ^ 1,)) + raw[1:]
        with self.assertRaisesRegex(ValueError, 'selection_native_container_code_changed'):
            m.collect()

    def test_duplicate_missing_offscreen_and_bad_index_are_distinct(self):
        source = {'state': 'source_dense_objects_observed', 'elements': ['0x1000', '0x2000', '0x3000'],
                  'elements_read': (0x8000, 96, 0x7178, 0x8000, 96)}
        selected = {'length': 1, 'getter_result_candidate': 0}
        cases = (
            ({**source, 'elements': ['0x1000', '0x1000', '0x3000']}, [0x1000], selected,
             'provider_source_contains_duplicate_models'),
            (source, [0x1000, 0x1000], selected, 'visible_roster_contains_duplicate_models'),
            (source, [0x4000], selected, 'visible_model_not_in_provider_source'),
            (source, [0x2000], selected, 'selected_model_not_visible'),
            (source, [0x1000], {**selected, 'getter_result_candidate': 3}, 'selected_index_outside_provider_source'),
            (source, [0x1000], {**selected, 'getter_result_candidate': True}, 'single_selection_unavailable'),
            (source, [0x1000], {**selected, 'length': 2}, 'single_selection_unavailable'),
            (source, [0x1000], {**selected, 'length': True}, 'single_selection_unavailable'),
            (source, [0x1000], {**selected, 'length': 1.0}, 'single_selection_unavailable'),
        )
        for container, models, choice, state in cases:
            with self.subTest(state=state):
                result = training._map_source_rows(container, visible_rows(models), choice)
                self.assertEqual(result['state'], state)
                self.assertIsNone(result.get('selected_visible_index_candidate'))
        alias = deepcopy(source)
        alias['elements_read'] = (0x9fff, 96, 0x7178, 0x9fff, 96)
        with self.assertRaisesRegex(ValueError, 'aliases_visible_data_storage'):
            training._map_source_rows(alias, visible_rows([0x1000]), selected)

    def test_interface_exact_namespace_and_ambiguity_precede_dispatch(self):
        m = ArrayFixture()
        view = m.view
        table, count, owner = 0x11000, 2, 0x12028
        rows = ({'address': owner, 'rows': table, 'count': count, 'base_index': 0},)
        name, namespace, other = 0x13000, 0x14000, 0x15000
        qname = {'interned_name': {'node': hex(name)}, 'namespace': {'address': hex(namespace)}}

        def row(ns):
            return struct.pack('<QqIiQ32x', name, -1, 14 << 6, 3, ns)

        item = {'as3': 0x20000, 'traits': 0x22000}
        for raw in (row(other) + row(other), row(namespace) + row(namespace)):
            view = Mock()
            view.read.return_value = raw
            with patch.object(training, '_dispatch') as dispatch, self.assertRaisesRegex(
                    ValueError, 'exact_dispatch_ambiguous:source'):
                training._route_method(view, item, rows, qname, 'source', (12, 14),
                    training.COLLECTION_CLASS, '0x21000', training.SOURCE_GETTER, (1, 1, 5, 6), 64)
            dispatch.assert_not_called()
        view.read.return_value = row(namespace) + row(other)
        with (patch.object(training, '_dispatch', return_value=({}, {'declaration': {
                'class': {'qualified_name': training.COLLECTION_CLASS}, 'abc_file': '0x21000',
                'traits': hex(owner - 0x28)}, 'row_abc_file': '0x23000'})),
              patch.object(training, '_original') as original,
              self.assertRaisesRegex(ValueError, 'declaring_owner')):
            training._route_method(view, item, rows, qname, 'source', (12, 14),
                training.COLLECTION_CLASS, '0x21000', training.SOURCE_GETTER, (1, 1, 5, 6), 64)
        original.assert_not_called()

    def test_prefix_budget_is_reserved_for_original_reverse_pass(self):
        method = {'dispatch': {'declaration': {'abc_file': '0x12340'}},
                  'instruction_symbols': {'instructions': [{'offset': 17}]}}
        provider = {'target_class': {'qualified_name': training.COLLECTION_CLASS},
                    'target_native_parent': 'flash.events::EventDispatcher'}

        for maximum, forward_limit in ((2000, 1000), (3000, 1500)):
            with self.subTest(maximum=maximum):
                view = Mock(maximum=maximum)

                def exhausted(*_):
                    self.assertEqual(view.maximum, forward_limit)
                    raise ValueError('focus_domain_read_limit')

                with (patch.object(training, '_filtered_rebuild_profile', return_value=True),
                      patch.object(training, '_route_operand'),
                      patch.object(training, '_resolve', side_effect=exhausted)):
                    result = training._provider_selection_source(view, Mock(), {}, (), method, {}, provider, {}, 64)
                self.assertEqual(result['state'], 'provider_route_remaining_read_budget')
                self.assertEqual(view.maximum, maximum)
                self.assertIsNone(result['selected'])
                self.assertFalse(result['product_eligible'])

    def test_provider_route_connects_one_read_row_but_never_chooses_competing_getters(self):
        view = Mock(maximum=2000, base=0x140000000)
        view.q.side_effect = [view.base + training.CLASS_TRAITS_VTABLE, 0x98000]
        vlist = {'as3': 0x20000, 'traits': 0x21000}
        declaration = {'abc_file': '0x23000'}
        method = {'dispatch': {'declaration': declaration}, 'instruction_symbols': {'instructions': [{'offset': 17}]}}
        route = {'method': method}
        qname = {'interned_name': {'node': '0x30000'}, 'namespace': {'address': '0x31000'}}
        provider_raw = struct.pack('<Q', 0x60000)
        source_raw = struct.pack('<Q', 0x70000)
        provider = {'target_class': {'qualified_name': training.COLLECTION_CLASS},
                    'target_native_parent': 'flash.events::EventDispatcher',
                    'target_traits_pointer_candidate': '0x62000',
                    'raw_hex': provider_raw.hex(), 'binding': {'row_address': '0x24000'},
                    'read_tuple': (0x20100, 8, 0x20200, 0x20000, 0x108)}
        source = {'binding': {'row_address': '0x64000',
                  'raw_hex': struct.pack('<32xQ24x', 0x65000).hex()},
                  'read_tuple': (0x60100, 8, 0x20100, 0x60000, 0x108)}
        getter = {'storage_kind': 14, 'offset_or_index': 4}
        setter = {'storage_kind': 13, 'offset_or_index': 90}
        selection = {'qnames': {'length': qname}, 'length': 1, 'getter_result_candidate': 1}
        array = {'state': 'source_dense_objects_observed', 'elements': ['0x1000', '0x2000'],
                 'elements_read': (0x8000, 64, 0x7178, 0x8000, 64)}

        def resolved(_, _origin, specs):
            return {name: qname for _, name, *_ in specs}

        def metadata(*args, **kwargs):
            return route, {3: {}, 14: {}, 17: {}}

        def observe_cache(current_view, *_args):
            self.assertEqual(current_view.maximum, 1000)
            return {'state': 'distinct_source'}

        with (patch.object(training, '_filtered_rebuild_profile', return_value=True),
              patch.object(training, '_route_operand', side_effect=lambda _, name, kind, uri: ({}, name, kind, uri)),
              patch.object(training, '_resolve', side_effect=resolved),
              patch.object(training, '_route_method', side_effect=metadata) as methods,
              patch.object(training, '_route_field', side_effect=[(provider, provider_raw), (source, source_raw),
                                                                 (provider, provider_raw)]),
              patch.object(training, '_containers', return_value=()),
              patch.object(training, '_length_rows', side_effect=[[setter, getter], [getter, getter]]),
              patch.object(training, '_selection_container', return_value=array) as container,
              patch.object(training, '_renderer_data_route', return_value={'current_fixture': True}),
              patch.object(training, '_provider_filtered_cache', side_effect=observe_cache) as filtered_cache):
            args = (view, Mock(), vlist, (), method, selection, provider, visible_rows([0x2000, 0x1000]), 1024)
            mapped = training._provider_selection_source(*args)
            ambiguous = training._provider_selection_source(*args)
        self.assertIs(methods.call_args_list[1].kwargs['binding'], getter)
        self.assertEqual(methods.call_count, 3)
        container.assert_called_once()
        filtered_cache.assert_called_once_with(view, vlist, (), method, 0x70000, array)
        self.assertEqual(mapped['filtered_source_cache'], {'state': 'distinct_source'})
        self.assertEqual(mapped['selected_visible_index_candidate'], 0)
        self.assertIsNone(mapped['selected'])
        self.assertFalse(mapped['selection_to_visible_roster_verified'])
        self.assertEqual(ambiguous['state'], 'provider_route_current_getter_unresolved')
        self.assertNotIn('source_array', ambiguous)

    def test_filtered_cache_reads_exact_owner_and_rechecks_the_reference(self):
        item = {'as3': 0x20000, 'owner_slot': 0x30000}
        method = {'dispatch': {'declaration': {'traits': '0x40000', 'abc_file': '0x50000'}},
                  'instruction_symbols': {'instructions': [{'offset': 8}, {'offset': 30}]}}
        chain = ()
        pointer = 0x60000
        flag_key = (0x20101, 1, 0x30000, 0x20000, 0x102)
        cache_key = (0x20108, 8, 0x30000, 0x20000, 0x110)
        header_key = (pointer, 0x30, cache_key[0], pointer, 0x30)
        header = bytes(range(0x30))
        source = {'target_header_hex': header.hex()}
        namespace = {'namespace': {'address': '0x70000'}}

        def resolve(_view, _declaration, specs):
            return {name: namespace for _, name, _, _ in specs}

        def field(_view, _chain, _qname, name, kinds):
            self.assertEqual(kinds, (5,) if name == '_filteredItemsInvalid' else (3,))
            return [{'slot_container': '0x40028',
                     'offset_or_index': 0x101 if name == '_filteredItemsInvalid' else 0x108,
                     'raw_hex': struct.pack('<40xQ16x', 0x50000).hex()}]

        for flag, cached, state, keys in (
                (b'\0', pointer, 'same_current_source_array', (flag_key, cache_key, header_key)),
                (b'\1', pointer, 'invalid', (flag_key,)),
                (b'\0', 0, 'null', (flag_key, cache_key)),
                (b'\0', pointer + 8, 'distinct_source', (flag_key, cache_key)),
                (b'\2', pointer, 'provider_route_filtered_flag_noncanonical', (flag_key,)),
                (b'\0', pointer, 'provider_route_filtered_source_target_changed', (flag_key, cache_key, header_key))):
            with self.subTest(state=state):
                data = {flag_key: flag, cache_key: struct.pack('<Q', cached), header_key: header}
                if state == 'provider_route_filtered_source_target_changed':
                    data[header_key] = bytes(0x30)
                reader = Mock(side_effect=lambda *key: data[key])
                view = training._LinkReads(reader, 0x140000000, 20, 3, current=lambda: None)
                with (patch.object(training, '_route_operand', side_effect=lambda _, *args: (None, *args)),
                      patch.object(training, '_resolve', side_effect=resolve),
                      patch.object(training, '_exact_rows', side_effect=field)):
                    if state.startswith('provider_route_'):
                        with self.assertRaisesRegex(ValueError, state):
                            training._provider_filtered_cache(view, item, chain, method, pointer, source)
                        self.assertEqual(tuple(call.args for call in reader.call_args_list), keys)
                        continue
                    observed = training._provider_filtered_cache(view, item, chain, method, pointer, source)
                self.assertEqual(observed['state'], state)
                self.assertEqual(tuple(call.args for call in reader.call_args_list), keys)
                if cached == pointer and flag == b'\0':
                    self.assertEqual(observed['target_header_read'], header_key)
                    data[cache_key] = struct.pack('<Q', pointer + 8)
                    with self.assertRaisesRegex(ValueError, 'focus_domain_bytes_changed'):
                        view.finish()
                else:
                    self.assertNotIn('target_header_read', observed)
                    view.finish()
                    self.assertEqual(tuple(call.args for call in reader.call_args_list), keys + keys[::-1])

    def test_filtered_cache_only_recovers_from_missing_binding_or_local_budget(self):
        method = {'dispatch': {'declaration': {}}, 'instruction_symbols': {'instructions': [{'offset': 8}]}}
        args = (Mock(), {}, (), method, 0x60000, {})
        for error, state in (
                ('dropdown_expansion_namespace_cache_unmaterialized', 'current_binding_unresolved'),
                ('current_home_select_predicate_exact_dispatch_ambiguous:_filteredItemsInvalid',
                 'current_binding_unresolved'),
                ('focus_domain_read_limit', 'remaining_read_budget'),
                ('current_training_list_impl_provider_route_field_declaring_owner_disagrees:_filteredItemsInvalid',
                 None),
                ('focus_domain_bytes_changed', None),
                ('focus_domain_deadline', None)):
            with (self.subTest(error=error),
                  patch.object(training, '_route_operand'),
                  patch.object(training, '_resolve', return_value={'_filteredItemsInvalid': {}}),
                  patch.object(training, '_route_field', side_effect=ValueError(error))):
                if state is None:
                    with self.assertRaisesRegex(ValueError, error):
                        training._provider_filtered_cache(*args)
                else:
                    self.assertEqual(training._provider_filtered_cache(*args)['state'], state)

    def test_renderer_getdata_must_return_the_exact_already_owned_field_for_every_row(self):
        origin = {'traits': '0x41000', 'abc_file': '0x42000'}
        view = Mock(base=0x140000000)
        binding = {'slot_container': '0x41028', 'row_address': '0x43000',
                   'raw_hex': struct.pack('<40xQ16x', 0x42000).hex()}
        current = {'as3': 0x30000, 'owner_slot': 0x31000, 'display': 0x32000, 'traits': 0x41000}
        visible = {'rows': [{'row': current, 'data': {'binding': binding}},
                            {'row': {**current, 'as3': 0x35000}, 'data': {'binding': {**binding, 'raw_hex': '00'}}}]}
        qname = {'interned_name': {'node': '0x30000'}, 'namespace': {'address': '0x31000'}}
        with (patch.object(training, '_containers', return_value=()),
              patch.object(training, 'OriginalABC') as original,
              patch.object(training, '_route_operand'),
              patch.object(training, '_resolve', side_effect=[{'getData': qname}, {'_data': qname}]),
              patch.object(training, '_route_method', return_value=(
                  {'method': {'dispatch': {'declaration': origin}}}, {3: {}})),
              patch.object(training, '_exact_rows', return_value=[binding]),
              self.assertRaisesRegex(ValueError, 'renderer_data_binding_disagrees')):
            original.return_value.multiname.return_value = {'namespace_id': 65, 'string': {'index': 245}}
            training._renderer_data_route(view, visible, '0x42000',
                {'abc_file_owner_slot': '0x44000'}, 64)


if __name__ == '__main__':
    unittest.main()
