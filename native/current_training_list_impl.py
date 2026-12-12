"""Research the current VList implementation without invoking any AS3 method."""
import hashlib
import math
import struct

from native.as3_catalog import decode_slot_rows, qualified_class_name
from native.abc_original_body import OriginalABC
from native.as3_event_listener import INSTANCE as EVENT_DISPATCHER_INSTANCE, PARENT_TRAITS as EVENT_DISPATCHER_TRAITS
from native.as3_object_reference import CUSTOM_TRAITS_VTABLE, GENERIC_INSTANCE_VTABLE, discover_object
from native.current_enabled_contract import _original, _verified_instructions
from native.current_home_select_predicate import _exact_rows
from native.current_input_method_link import _LinkReads, _resolve
from native.current_menu_probe import BUILD_ID, number
from native.current_named_original_method import _dispatch, _find_row
from native.current_object_methods import _containers
from native.current_object_original_abc import GETTER_STORAGE_EVIDENCE
from native.focus_input_scope import _symbol
from native.focus_manager_domain import _ptr


PHASE = 'current_training_list_impl'
LIST_CLASS = 'core.components::VList'
DECLARING_CLASS = 'core.components.abstract::ListBase'
VLIST_SETTER = bytes.fromhex('d030d066ee15d14f81030147')
SETTER = {'name': 'setSelectedIndex', 'namespace_kind_low4': 0, 'namespace_uri': '', 'storage_kind': 11}
MAX_READS = 2000
MAX_PROVIDER_SELECTION_READS = 3000
MAX_SECONDS = 3
MAX_CODE_BYTES = 1024
GETTERS = {'getSelectedIndex': (11,), 'selectedIndex': (12, 14)}

LIST_IMPL_CLASS = 'core.components.abstract::ListImpl'
SELECTION_GETTER = bytes.fromhex('d030d066fc0266c40824001403000024ff48d066fc02240066bf2148')
SELECTION_SETTER = bytes.fromhex('d030d1d0468203001401000047d0d156014f80030147')
SELECTED_ITEM = bytes.fromhex('d030d04682030024ff140200002048d066f90246971100d04682030066bf2148')
FILTERED_NAMESPACE = 'core.components.abstract'
FILTERED_REBUILD = bytes.fromhex(
    'd030d02668fe10d066fe10120e0000d0d04698110068ff10d02768fe10d066ff1048')
FILTERED_REBUILD_CLASS = 'core.components.abstract::MenuBase'
FILTERED_REBUILD_URI = 'core.components.abstract:MenuBase'
FILTERED_PROVIDER = bytes.fromhex('d030d066fd1011030000560048d066fd1066b80348')
SOURCE_GETTER = bytes.fromhex('d030d066cb0848')
RENDERER_GET_DATA = bytes.fromhex('d030d066d60e48')
COLLECTION_CLASS = 'core.dataStructures::DataStoreCollection'
COLLECTION_SOURCE_URI = 'core.dataStructures:ICollection'
RENDERER_DATA_URI = 'core.components:IItemRenderer'
BUTTON_DATA_URI = 'core.components:Button'
MAX_FILTERED_ABC_BYTES = 512 * 1024
FILTERED_ABC_CHUNK_BYTES = 4096
MAX_SELECTED_INDICES = 64
IMAGE_TEXT = (0x1000, 0x4db598e)
IMAGE_RDATA = (0x4db6000, 0x5e655e4)
LENGTH_NAME = 0x4df13ac
CLASS_TRAITS_VTABLE = 0x4df18c8
# Each entry ties exact instance/Traits/storage vptrs to native length and numeric-index code.
CONTAINERS = {
    0x4df97a0: ('Array', 0x4df9860, None,
        0x5e69660, 0x4172a0, 0x5f17ca8, 0x3eb030, 0x3eacf0, 0x40, 0x78, 0x20, (
        (0x4172a0, 44, '363ce2d6ca0ecbc4ca16a3388e4b8c75bb5854e3d07c33b072116ef1023f48c1'),
        (0x3eb030, 6, '134fa7699697e2b17f2dd11735bfbddf455a1d62720f78e40cbd6b72493b7ec3'),
        (0x3eac60, 128, '43e6bd9cbafc279967de738d9d961d65f3efef4bf6cd869851021f5b80fa77df'),
        (0x3eacf0, 56, '9fecd3c00b6179c5b160ff1bb494ae0741e41bb9e9fc8b4cebeeb7b860c29cdc'),
        (0x3e8e40, 36, 'fd99159c3e0f7e799382a65ded485a65fa9f878d512d76c3e054aea48861d7ce'),
        (0x352460, 143, '54e179194fc262ab0e3a19773faf3246492ca3c5541780b28ee3c28d44e09d4e'),
    )),
    0x4e021d0: ('Vector$int', 0x4e02290, 0x4e021a8,
        0x5e6d550, 0x439830, 0x5f18f40, 0x434060, 0x433e90, 0x60, 0x58, 0x4, (
        (0x439830, 44, 'a1628472f5ce4f5d652fca9e1c9e82aede6af2f7f0bfccb3923fea9bd95d7a89'),
        (0x434060, 6, '49f931c0a98da805afb243c2120e6cc581e6ef4ce45448052d24f45886c8e436'),
        (0x433e10, 112, '539e768b490aeb358dc0a495a60979e157b6f8d4145bef823d377a77a1ac802c'),
        (0x433e90, 118, '1f0d0fe51c1f5bcc6499e04575a805c9efe0402e85d3fbea2627ec25547d97e3'),
    )),
    0x4e02408: ('Vector$uint', 0x4e024c8, 0x4e023e0,
        0x5e6d9a0, 0x439a30, 0x5f190b0, 0x435060, 0x434e90, 0x60, 0x58, 0x4, (
        (0x439a30, 44, 'c4a95792c249cb6b7c6842a80cabed0700309bd0c4c4943c3b2c93891be5bc70'),
        (0x435060, 6, '49f931c0a98da805afb243c2120e6cc581e6ef4ce45448052d24f45886c8e436'),
        (0x434e10, 112, '8ef06a05a699a69f3cea0d438effd1e281860a5115d2f9968a86ada0d5d56ef5'),
        (0x434e90, 118, 'b49c5389edd431d2066a252cb8f246eb56501920fcba0fe142663303c2f70260'),
    )),
    0x4e02640: ('Vector$double', 0x4e02700, 0x4e02618,
        0x5e6ddf0, 0x4319f0, 0x5f19220, 0x436010, 0x435e30, 0x60, 0x58, 0x8, (
        (0x4319f0, 44, 'd16107c15aa728c38dbd14c45a922b87b24b5e54964674b6d4a9bb45bfefb456'),
        (0x436010, 6, '49f931c0a98da805afb243c2120e6cc581e6ef4ce45448052d24f45886c8e436'),
        (0x435db0, 112, 'd48752fcb9c1441bc269ab5677b5a2970fcbbad4567bb45e1b45609b4e87b4c2'),
        (0x435e30, 126, '9034ed0c0a91c93f20280cc1aed75c5aa055454be2435b12b26091f62716ca38'),
    )),
    0x4e02a60: ('Vector$object', 0x4e02b20, 0x4e02158,
        0x5e6e690, 0x439630, 0x5f18dd0, 0x437fb0, 0x437e00, 0x60, 0x58, 0x20, (
        (0x439630, 44, '791c4d0c6c5db128aef6a99da5b5360329c4a36a047dd8231423bc73977c08e2'),
        (0x437fb0, 6, '49f931c0a98da805afb243c2120e6cc581e6ef4ce45448052d24f45886c8e436'),
        (0x437e00, 137, '95552bd74603632d28fba9b1673d7ce6a2db106f19491043a4360ba5e5a6f996'),
        (0x352460, 143, '54e179194fc262ab0e3a19773faf3246492ca3c5541780b28ee3c28d44e09d4e'),
    )),
}


def _fail(reason):
    raise ValueError('current_training_list_impl_' + reason)


def _wrapper_operands(method):
    checked = _verified_instructions(method)
    body = method['original_body']
    h = body['header']
    if (checked is None or bytes.fromhex(body['code_hex']) != VLIST_SETTER or
            method['dispatch']['declaration']['class']['qualified_name'] != DECLARING_CLASS or
            (h['max_stack'], h['local_count'], h['init_scope_depth'], h['max_scope_depth']) != (2, 2, 12, 13)):
        _fail('vlist_delegate_body_unsupported')
    decoded, rows = checked
    if ([row['name'] for row in decoded] != ['getlocal0', 'pushscope', 'getlocal0', 'getproperty',
                                             'getlocal1', 'callpropvoid', 'returnvoid'] or
            decoded[5]['operands'][1:] != [1]):
        _fail('vlist_delegate_operand_unsupported')
    return (_symbol(rows[3], '_listImpl', kind=3, uri=''),
            _symbol(rows[5], 'setSelectedIndex', kind=0, uri=''))


def _raw_index(view, target, binding):
    offset, kind = binding['offset_or_index'], binding['storage_kind']
    if kind not in (6, 7):
        return {'state': 'index_storage_unsupported', 'binding': binding}
    if type(offset) is not int or not 0x40 <= offset <= 4092 or offset % 4:
        _fail('index_storage_outside_verified_instance_span')
    s, owner = target['as3'], target['owner_slot']
    address = s + offset
    raw = view.read(address, 4, owner, s, offset + 4)
    return {'state': 'owned_index_bytes_observed', 'binding': binding,
            'read_tuple': [address, 4, owner, s, offset + 4],
            'raw_hex': raw.hex(), 'integer_candidate': int.from_bytes(raw, 'little', signed=kind == 6)}


def _direct_index(view, target, chain, method, *, setter):
    checked = _verified_instructions(method)
    if checked is None:
        return None
    decoded, rows = checked
    expected = (['getlocal0', 'pushscope', 'getlocal0', 'getlocal1', 'setproperty', 'returnvoid'] if setter else
                ['getlocal0', 'pushscope', 'getlocal0', 'getproperty', 'returnvalue'])
    h = method['original_body']['header']
    if ([row['name'] for row in decoded] != expected or
            h['local_count'] != (2 if setter else 1) or h['max_stack'] != (2 if setter else 1) or
            h['max_scope_depth'] != h['init_scope_depth'] + 1):
        return None
    entry = rows[4 if setter else 3]
    symbol = entry['multiname']
    name = symbol.get('string', {}).get('text')
    namespace = symbol.get('original_namespace', {})
    kind, uri = namespace.get('native_kind'), namespace.get('uri_text')
    if type(name) is not str or not name or type(kind) is not int or type(uri) is not str:
        return None
    symbol = _symbol(entry, name, kind=kind, uri=uri)
    if symbol['index'] != entry['operands'][0]:
        _fail('index_operand_index_disagrees')
    qname = _resolve(view, method['dispatch']['declaration'], [(symbol, name, kind, uri)])[name]
    binding, = _exact_rows(view, chain, qname, name, range(-16, 16))
    return {'qname': qname, **_raw_index(view, target, binding)}


def _public_getters(view, catalog):
    matches = {name: [] for name in GETTERS}
    for container in catalog['containers']:
        for row in container['slots']:
            name = row.get('name')
            if name not in matches:
                continue
            namespace = view.namespace(number(row['namespace_pointer']), number(row['row_address']) + 24)
            if (namespace['kind_low4'], namespace['uri']['text']) == (0, ''):
                matches[name].append(row)
    return matches


def _length_rows(view, chain, qname):
    identity = (number(qname['interned_name']['node']), number(qname['namespace']['address']))
    matches = []
    for group in chain:
        table, count, container = (group[k] for k in ('rows', 'count', 'address'))
        size = count * 64
        for start in range(0, size, 4096):
            raw = view.read(table + start, min(4096, size - start), container + 16, table, size)
            for row in decode_slot_rows(raw, group['base_index'] + start // 64):
                if (row['name_node'], row['namespace_pointer']) == identity:
                    row.update(slot_container=container, row_address=table + start + row['relative_index'] * 64)
                    matches.append(row)
    return matches


def _native_length_binding(view, pointer, traits, rows, member):
    getters = [row for row in rows if row['storage_kind'] in (12, 14)]
    if (not 1 <= len(getters) <= 2 or len({row['storage_kind'] for row in rows}) != len(rows)
            or any(row['storage_kind'] not in (12, 13, 14) for row in rows)
            or any(row['slot_container'] != traits + 0x28 or
                   struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 40)[0] for row in getters)
            or len({row['offset_or_index'] for row in getters}) != 1
            or len({bytes.fromhex(row['raw_hex'])[32:48] for row in getters}) != 1):
        return None
    index = getters[0]['offset_or_index']
    table = _ptr(view.q(traits + 0xb8, pointer + 0x28, traits, 0xf0), 'selection_length_method_table')
    backlink, values, count = struct.unpack('<3Q', view.read(table, 24, traits + 0xb8, table, 24))
    if backlink != traits or not 0 <= index < count <= 2048:
        _fail('selection_length_method_table_bounds_or_backlink')
    address = _ptr(values, 'selection_length_method_values') + 32 * index
    raw = view.read(address, 32, table + 8, values, count * 32)
    if struct.unpack_from('<I', raw)[0] != 5 or struct.unpack_from('<Q', raw, 16)[0] != view.base + member:
        return None
    return {'metadata_index': index, 'value_address': hex(address), 'value_hex': raw.hex(),
            'native_descriptor_rva': hex(member),
            'getter_row_addresses': [hex(row['row_address']) for row in getters]}


def _index_integer(raw, name):
    if name in ('Array', 'Vector$object'):
        flags = struct.unpack_from('<I', raw)[0]
        kind = flags & 0x1f
        if flags & 0x200 or kind not in (2, 3, 4):
            return None
        raw = raw[16:]
    else:
        kind = {'Vector$int': 2, 'Vector$uint': 3, 'Vector$double': 4}[name]
    value = struct.unpack_from({2: '<i', 3: '<I', 4: '<d'}[kind], raw)[0]
    if type(value) is float and (not math.isfinite(value) or not value.is_integer()):
        return None
    return int(value) if -(1 << 31) <= value < 1 << 31 else None


def _selection_container(view, module, pointer, owner, declared, length_qname, result, *, objects=False):
    header = view.read(pointer, 0x30, owner, pointer, 0x30)
    first, traits = struct.unpack_from('<Q', header)[0], struct.unpack_from('<Q', header, 0x28)[0]
    rva = first - view.base
    result.update(target_header_hex=header.hex(), vtable_rva_candidate=hex(rva),
                  target_traits_pointer_candidate=hex(traits))
    if rva % 8 or not IMAGE_RDATA[0] <= rva <= IMAGE_RDATA[1] - 0x38:
        return result
    target = struct.unpack('<Q', module(rva + 0x30, 8))[0] - view.base
    if IMAGE_TEXT[0] <= target < IMAGE_TEXT[1]:
        result['index_slot30_target_rva_candidate'] = hex(target)
        result['index_slot30_prefix_hex'] = module(target, min(24, IMAGE_TEXT[1] - target)).hex()
    profile = CONTAINERS.get(rva)
    if objects and (profile is None or profile[0] != 'Array'):
        return result
    if profile is None:
        if rva == GENERIC_INSTANCE_VTABLE and traits:
            traits = _ptr(traits, 'selection_custom_traits')
            if view.q(traits, pointer + 0x28, traits, 0x48) == view.base + CUSTOM_TRAITS_VTABLE:
                result.update(target_class=qualified_class_name(view.read, build_id=BUILD_ID,
                    module_base=view.base, traits=traits, traits_owner_slot=pointer + 0x28),
                    current_length_rows=_length_rows(view, _containers(view, traits, pointer), length_qname))
        return result
    (name, traits_vtable, storage_vtable, member, thunk, cell, leaf, expected_index,
     length_offset, data_offset, stride, windows) = profile
    if target != expected_index:
        _fail('selection_container_index_slot_changed')
    traits = _ptr(traits, 'selection_builtin_traits')
    traits_raw = view.read(traits, 0x48, pointer + 0x28, traits, 0x48)
    result['target_traits_header_hex'] = traits_raw.hex()
    if struct.unpack_from('<Q', traits_raw)[0] != view.base + traits_vtable:
        result['state'] = 'selection_container_traits_unsupported'
        return result
    if storage_vtable is not None and view.q(pointer + 0x40, owner, pointer, 0x78) != view.base + storage_vtable:
        _fail('selection_container_storage_vtable_changed')
    result.update(container_profile=name, container_storage_vtable_rva=(hex(storage_vtable)
                  if storage_vtable is not None else None))
    if declared is not None:
        result['declared_and_actual_instance_traits_match'] = declared == traits
    rows = _length_rows(view, _containers(view, traits, pointer), length_qname)
    length_binding = _native_length_binding(view, pointer, traits, rows, member)
    result.update(current_length_rows=rows, current_native_length_binding=length_binding)
    descriptor = module(member, 24)
    if (struct.unpack_from('<Q', descriptor)[0] != view.base + thunk or
            struct.unpack_from('<Q', descriptor, 16)[0] != view.base + LENGTH_NAME or
            module(LENGTH_NAME, 7) != b'length\0'):
        _fail('selection_length_native_descriptor_changed')
    live_cell = module(cell, 12)
    function, adjustment = struct.unpack('<Qi', live_cell)
    result.update(length_native_thunk_rva=hex(thunk), length_current_adjustment=adjustment,
                  length_current_target_rva=hex(function-view.base))
    if IMAGE_TEXT[0] <= function-view.base < IMAGE_TEXT[1]:
        result['length_current_target_prefix_hex'] = module(function-view.base,
            min(24, IMAGE_TEXT[1] - (function-view.base))).hex()
    if adjustment != 0 or function != view.base + leaf:
        result['state'] = 'selection_length_native_target_unreviewed'
        return result
    if length_binding is None:
        result['state'] = 'selection_length_current_dispatch_unverified'
        return result
    for address, size, digest in windows:
        if hashlib.sha256(module(address, size)).hexdigest() != digest:
            _fail('selection_native_container_code_changed')

    if declared != traits:
        result['state'] = 'selection_declared_type_not_bound_to_current_traits'
        return result

    size = 0x88 if name == 'Array' else 0x78
    if name == 'Array':
        length = struct.unpack('<I', view.read(pointer + length_offset, 4, owner, pointer, size))[0]
    else:
        length = view.q(pointer + length_offset, owner, pointer, size)
        if length > 0xffffffff:
            _fail('selection_vector_length_not_canonical')
    result['length'] = length
    if length > MAX_SELECTED_INDICES:
        result['state'] = 'selection_container_length_bound'
        return result
    if length == 0:
        if objects:
            result.update(state='source_dense_objects_observed', elements=[], elements_read=None)
        else:
            result.update(state='selection_container_empty', getter_result_candidate=-1)
        return result
    if name == 'Array':
        dense_count = view.q(pointer + 0x80, owner, pointer, size)
        result['dense_count'] = dense_count
        if not 1 <= dense_count <= length:
            result['state'] = 'selection_array_index_zero_not_in_reviewed_dense_storage'
            return result
        if objects and dense_count != length:
            result['state'] = 'source_array_not_fully_dense'
            return result
    else:
        dense_count = length
    data = _ptr(view.q(pointer + data_offset, owner, pointer, size), 'selection_data')
    if data < pointer + size and pointer < data + dense_count * stride:
        _fail('selection_container_data_alias')
    if objects:
        key = (data, dense_count * stride, pointer + data_offset, data, dense_count * stride)
        raw = view.read(*key)
        values = [_strong_object(raw[i:i + stride]) for i in range(0, len(raw), stride)]
        if any(value is None for value in values):
            result['state'] = 'source_array_contains_unreviewed_value'
            return result
        if any(data <= value < data + key[1] or pointer <= value < pointer + size for value in values):
            _fail('source_element_aliases_container_storage')
        result.update(state='source_dense_objects_observed', elements=[hex(value) for value in values],
                      elements_read=key, elements_hex=raw.hex())
        return result
    first = view.read(data, stride, pointer + data_offset, data, dense_count * stride)
    index = _index_integer(first, name)
    result.update(state='selection_container_first_element_observed', first_element_hex=first.hex(),
                  first_element_read=[data, stride, pointer + data_offset, data, dense_count * stride],
                  getter_result_candidate=index)
    return result


def _selection_storage(view, module, target, chain, methods):
    if target['class']['qualified_name'] != LIST_IMPL_CLASS:
        return None
    getter = methods['getSelectedIndex'].get('method')
    setter = methods['setSelectedIndex'].get('method')
    if getter is None or setter is None:
        return None
    declaration = getter['dispatch']['declaration']
    setter_decl = setter['dispatch']['declaration']
    for item, original, expected, locals_count in (
            (declaration, getter['original_body'], SELECTION_GETTER, 1),
            (setter_decl, setter['original_body'], SELECTION_SETTER, 2)):
        header = original['header']
        if (bytes.fromhex(original['code_hex']) != expected or
                item['class']['qualified_name'] != LIST_IMPL_CLASS or number(item['traits']) != target['traits'] or
                (header['max_stack'], header['local_count'], header['init_scope_depth'], header['max_scope_depth'])
                != (2, locals_count, 4, 5)):
            return None
    if declaration['abc_file'] != setter_decl['abc_file']:
        return None
    read_ops, write_ops = _verified_instructions(getter), _verified_instructions(setter)
    if read_ops is None or write_ops is None:
        return None
    read = {r['offset']:r for r in read_ops[1]}
    write = {r['offset']:r for r in write_ops[1]}
    private = _symbol(read[3], '_selectedIndices')
    if _symbol(read[19], '_selectedIndices') != private:
        _fail('selection_private_operand_disagrees')
    length = _symbol(read[6], 'length', kind=0)
    late = read[24]['multiname']
    if (late['index'] != read[24]['operands'][0] or late['kind'] != 6 or
            late['auxiliary'] != 0xffffffff or late['string_id'] != 0):
        _fail('selection_index_operand_unsupported')
    getter_qname = _symbol(write[4], 'getSelectedIndex', kind=0)
    qnames = _resolve(view, declaration, [(private, '_selectedIndices', 3, ''),
        (length, 'length', 0, ''), (getter_qname, 'getSelectedIndex', 0, '')])
    getter_row, = _exact_rows(view, chain, qnames['getSelectedIndex'], 'getSelectedIndex', (11,))
    if getter_row['row_address'] != methods['getSelectedIndex']['bindings'][0]['row_address']:
        _fail('selection_getter_operand_binding_disagrees')
    field, = _exact_rows(view, chain, qnames['_selectedIndices'], '_selectedIndices', (3,))
    offset = field['offset_or_index']
    raw = bytes.fromhex(field['raw_hex'])
    if (not 0x40 <= offset <= 4088 or offset % 8 or
            number(field['slot_container']) != target['traits'] + 0x28 or
            struct.unpack_from('<Q', raw, 40)[0] != number(declaration['abc_file'])):
        _fail('selection_field_owner_or_storage_unsupported')
    descriptor = struct.unpack_from('<Q', raw, 32)[0]
    result = {'state': 'selection_container_layout_unreviewed', 'field': field, 'qnames': qnames,
              'late_index_multiname_raw': late, 'declared_type_pointer': hex(descriptor),
              'declared_and_actual_instance_traits_match': None, 'getter_result_candidate': None,
              'selected': None, 'selection_to_visible_roster_verified': False,
              'property_lookup_verified': False, 'actual_invocation_verified': False, 'product_eligible': False}
    declared = None
    if descriptor:
        descriptor = _ptr(descriptor, 'selection_declared_traits')
        anchor = number(field['row_address']) + 32
        vtable = view.q(descriptor, anchor, descriptor, 8) - view.base
        result['declared_type_vtable_rva_candidate'] = hex(vtable)
        if vtable == CLASS_TRAITS_VTABLE:
            declared = view.q(descriptor + 0xd8, anchor, descriptor, 0xe0)
            result['declared_instance_traits_pointer'] = hex(declared)
    owner = target['as3'] + offset
    pointer = view.q(owner, target['owner_slot'], target['as3'], offset + 8)
    result.update(reference_raw=hex(pointer), reference_owner_slot=hex(owner))
    if pointer == 0:
        result['state'] = 'selection_field_null'
        return result
    _ptr(pointer, 'selection_container')
    if pointer in (target['as3'], target['traits'], descriptor, declared):
        _fail('selection_container_owner_alias')
    return _selection_container(view, module, pointer, owner, declared, qnames['length'], result)


def _collect_target(view, module, target, public_setter, budget):
    chain = _containers(view, target['traits'], target['as3'])
    catalog = target['catalog']
    identity = (public_setter['interned_name']['node'], public_setter['namespace']['address'])
    setter_rows = [row for group in catalog['containers'] for row in group['slots']
                   if (row.get('name_node'), row.get('namespace_pointer')) == identity]
    rows = {'setSelectedIndex': setter_rows, **_public_getters(view, catalog)}
    expected_kinds = {'setSelectedIndex': (11,), **GETTERS}
    methods = {}
    for name, matches in rows.items():
        result = {'state': 'absent' if not matches else 'ambiguous', 'bindings': matches}
        methods[name] = result
        if len(matches) != 1:
            continue
        binding, = matches
        kind = binding['storage_kind']
        if name == 'selectedIndex' and kind in (6, 7):
            result.update(_raw_index(view, target, binding))
            continue
        if kind not in expected_kinds[name]:
            result['state'] = 'method_storage_unsupported'
            continue
        try:
            table, dispatch = _dispatch(view, target['traits'], target['as3'], chain, binding)
        except ValueError as error:
            if str(error) != 'current_named_method_current_script_method_required':
                raise
            result['state'] = 'current_script_body_unavailable'
            continue
        if budget <= 0:
            _fail('combined_code_budget_exhausted')
        method = _original(view, dispatch, budget)
        budget -= method['original_body']['header']['code_length']
        result.update(state='current_original_observed', method_table=table, method=method,
                      direct_index=_direct_index(view, target, chain, method, setter=name == 'setSelectedIndex'))
        if kind in (12, 14):
            result['getter_index_evidence'] = dict(GETTER_STORAGE_EVIDENCE)
    return methods, _selection_storage(view, module, target, chain, methods), budget


def _current_catalog_row(view, chain, catalog, name, kind):
    matches = [row for container in catalog['containers'] for row in container['slots']
               if row.get('name') == name]
    if len(matches) != 1 or matches[0]['storage_kind'] != kind:
        return None
    record, = matches
    address = number(record['row_address'])
    node = view.string(number(record['name_node']), address, name)
    namespace = view.namespace(number(record['namespace_pointer']), address + 24)
    binding, = _exact_rows(view, chain, {'interned_name': node, 'namespace': namespace}, name, (kind,))
    if binding['row_address'] != record['row_address'] or binding['raw_hex'] != record['raw_hex']:
        _fail('selection_route_catalog_row_changed')
    return binding, namespace


def _read_route_field(view, item, entry, width):
    binding, namespace = entry
    offset = binding['offset_or_index']
    s, owner = item['as3'], item['owner_slot']
    if not 0x40 <= offset <= 4096 - width or (width != 1 and offset % 8):
        _fail('selection_route_field_range')
    key = (s + offset, width, owner, s, offset + width)
    raw = view.read(*key)
    return {'binding': binding, 'namespace': namespace, 'read_tuple': key, 'raw_hex': raw.hex()}, raw


def _selection_route_methods(view, target, chain, previous_methods, selection, budget, *, provider_selection=False):
    anchor = previous_methods['getSelectedIndex']['method']['dispatch']['declaration']
    namespace = selection['qnames']['getSelectedIndex']['namespace']['address']
    output = {}
    for name in ('getSelectedItem', 'getSelectedItems', 'setSelectedIndices'):
        if provider_selection and name != 'getSelectedItem':
            output[name] = {'state': 'not_requested_for_provider_selection'}
            continue
        entry = _current_catalog_row(view, chain, target['catalog'], name, 11)
        if entry is None or entry[1]['address'] != namespace:
            output[name] = {'state': 'exact_current_public_binding_unavailable'}
            continue
        binding, _ = entry
        # MethodTable selection is still derived from this exact current row.
        table, dispatch = _dispatch(view, target['traits'], target['as3'], chain, binding)
        declaration = dispatch['declaration']
        if (declaration['traits'] != anchor['traits'] or declaration['abc_file'] != anchor['abc_file']
                or number(binding['slot_container']) != target['traits'] + 0x28
                or dispatch['row_abc_file'] != anchor['abc_file']):
            _fail('selection_route_method_declaration_disagrees')
        if budget <= 0:
            _fail('combined_code_budget_exhausted')
        method = _original(view, dispatch, budget)
        budget -= method['original_body']['header']['code_length']
        output[name] = {'state': 'current_original_observed', 'binding': binding, 'method_table': table,
                        'method': method}
    return output, budget


def _read_selection_provider(view, vlist, chain, packet, declaration):
    catalog = packet.current_catalogs[vlist['traits']]
    entry = _current_catalog_row(view, chain, catalog, '_dataProvider', 3)
    if entry is None:
        return {'state': 'current_named_provider_slot_unavailable'}
    binding, _ = entry
    row_file = struct.unpack_from('<Q', bytes.fromhex(binding['raw_hex']), 40)[0]
    if row_file != number(declaration['abc_file']):
        return {'state': 'provider_slot_declaration_unreviewed', 'binding': binding}
    result, raw = _read_route_field(view, vlist, entry, 8)
    pointer = struct.unpack('<Q', raw)[0]
    # An ancestor SlotContainer is verified by its own path. The wrapper
    # method and this data field can have distinct declaring Traits.
    result.update(state='current_owned_provider_reference', reference_raw=hex(pointer), target_class=None,
                  declaring_slot_container=binding['slot_container'], declaring_abc_file=hex(row_file),
                  declaring_class_verified=False)
    if pointer == 0 or pointer & 7 or not pointer < 1 << 47:
        return result
    anchor = result['read_tuple'][0]
    header = view.read(pointer, 0x30, anchor, pointer, 0x30)
    vptr, traits = struct.unpack_from('<Q', header)[0], struct.unpack_from('<Q', header, 0x28)[0]
    rva = vptr - view.base
    result.update(target_header_hex=header.hex(), target_vtable_rva_candidate=hex(rva),
                  target_traits_pointer_candidate=hex(traits))
    profile = CONTAINERS.get(rva)
    if rva == GENERIC_INSTANCE_VTABLE and 0 < traits < 1 << 47 and traits % 8 == 0:
        if view.q(traits, pointer + 0x28, traits, 0x48) == view.base + CUSTOM_TRAITS_VTABLE:
            result['target_class'] = qualified_class_name(view.read, build_id=BUILD_ID,
                module_base=view.base, traits=traits, traits_owner_slot=pointer + 0x28)
    if rva == EVENT_DISPATCHER_INSTANCE and 0 < traits < 1 << 47 and traits % 8 == 0:
        if view.q(traits, pointer + 0x28, traits, 0xb8) == view.base + CUSTOM_TRAITS_VTABLE:
            parent = view.q(traits + 0xb0, pointer + 0x28, traits, 0xb8)
            if parent and parent != traits:
                parent = _ptr(parent, 'provider_parent_traits')
                parent_vptr = view.q(parent, traits + 0xb0, parent, 8) - view.base
                result['target_parent_traits_vtable_rva_candidate'] = hex(parent_vptr)
                if parent_vptr == EVENT_DISPATCHER_TRAITS:
                    result['target_native_parent'] = 'flash.events::EventDispatcher'
                    result['target_class'] = qualified_class_name(view.read, build_id=BUILD_ID,
                        module_base=view.base, traits=traits, traits_owner_slot=pointer + 0x28)
    if profile is not None and 0 < traits < 1 << 47 and traits % 8 == 0:
        type_matches = view.q(traits, pointer + 0x28, traits, 0x48) == view.base + profile[1]
        if type_matches and (profile[2] is None
                or view.q(pointer + 0x40, anchor, pointer, 0x78) == view.base + profile[2]):
            result['native_storage_type_candidate'] = profile[0]
    return result


def _read_visible_data(view, packet, vlist, chain, visible):
    rows, vector = visible
    pointer, anchor, data = (number(vector[key]) for key in ('address', 'owner_slot', 'data'))
    count = vector['count']
    if (type(count) is not int or not 1 <= count <= 32 or len(rows) != count
            or len(vector['elements']) != count or vector['current_display_membership_verified'] is not True):
        _fail('selection_route_current_visible_vector_required')
    entry = _current_catalog_row(view, chain, packet.current_catalogs[vlist['traits']], '_visibleItemRenderers', 3)
    if entry is None:
        _fail('selection_route_visible_vector_binding_unavailable')
    field, raw = _read_route_field(view, vlist, entry, 8)
    if field['read_tuple'][0] != anchor or struct.unpack('<Q', raw)[0] != pointer:
        _fail('selection_route_visible_vector_owner_disagrees')
    if (view.q(pointer, anchor, pointer, 0x78) != view.base + 0x4e02a60
            or view.q(pointer + 0x40, anchor, pointer, 0x78) != view.base + 0x4e02158
            or struct.unpack('<2Q', view.read(pointer + 0x58, 16, anchor, pointer, 0x78)) != (data, count)):
        _fail('selection_route_visible_vector_storage_disagrees')
    values = view.read(data, count * 32, pointer + 0x58, data, count * 32)
    result, seen = [], set()
    row_bindings = {}
    for i, ((item, display_slot, display_index), element) in enumerate(zip(rows, vector['elements'], strict=True)):
        s, owner, traits, display = (item[key] for key in ('as3', 'owner_slot', 'traits', 'display'))
        flags, pointer = struct.unpack_from('<I12xQ', values, i * 32)
        if (flags & 0x21f != 0xc or pointer != s or s in seen or owner != data + i * 32 + 16
                or element['index_zero_based'] != i or number(element['value_address']) != data + i * 32
                or number(element['flags']) != flags or number(element['as3']) != s
                or number(element['display']) != display or number(element['display_owner_slot']) != display_slot
                or element['display_child_index'] != display_index
                or packet.class_name(item) != 'components.itemRenderers::SessionPanelListButton'
                or view.q(s, owner, s, 0x90) - view.base not in (0x4e15b00, 0x4e15998)
                or view.q(s + 0x28, owner, s, 0x90) != traits or view.q(s + 0x88, owner, s, 0x90) != display
                or view.q(display, display_slot, display, 0xe8) != view.base + 0x04def008):
            _fail('selection_route_visible_row_identity_disagrees')
        seen.add(s)
        if traits not in row_bindings:
            row_bindings[traits] = _current_catalog_row(view, _containers(view, traits, s),
                                                       packet.current_catalogs[traits], '_data', 2)
        binding = row_bindings[traits]
        row_data = {'state': 'current_named_inline_data_unavailable'}
        if binding is not None:
            row_data, raw = _read_route_field(view, item, binding, 32)
            flags, payload = struct.unpack_from('<I12xQ', raw)
            row_data.update(state='current_owned_inline_data_observed', flags_raw=hex(flags),
                            strong_instance_pointer_candidate=hex(payload)
                            if flags & 0x21f == 0xc and 0 < payload < 1 << 47 and payload % 8 == 0 else None)
        result.append({'visible_index': i, 'row': packet.describe(item), 'data': row_data})
    return {'vector_field': field, 'rows': result}


def _qname_identity(row):
    return row['interned_name']['node'], row['namespace']['address']


def _strong_object(raw):
    if type(raw) is not bytes or len(raw) != 32:
        return None
    flags, pointer = struct.unpack_from('<I12xQ', raw)
    return pointer if flags & 0x21f == 0xc and 0 < pointer < 1 << 47 and pointer % 8 == 0 else None


def _filtered_rebuild_profile(method):
    body = method['original_body']
    declaration = method['dispatch']['declaration']
    if (bytes.fromhex(body['code_hex']) != FILTERED_REBUILD or
            declaration.get('class', {}).get('qualified_name') != FILTERED_REBUILD_CLASS):
        return False
    checked = _verified_instructions(method)
    header = body['header']
    if checked is None or tuple(header[k] for k in
            ('max_stack', 'local_count', 'init_scope_depth', 'max_scope_depth')) != (2, 1, 11, 12):
        return False
    rows = {row['offset']: row for row in checked[1]}
    for offsets, name, kind, uri in (
            ((4, 8, 26), '_filteredItemsInvalid', 1, FILTERED_REBUILD_URI),
            ((17,), '__getFilteredItems', 1, FILTERED_REBUILD_URI),
            ((21, 30), '_filteredItems', 3, '')):
        symbols = [_symbol(rows[offset], name, kind=kind, uri=uri) for offset in offsets]
        if any(symbol['index'] != rows[offset]['operands'][0] or symbol != symbols[0]
               for offset, symbol in zip(offsets, symbols, strict=True)):
            _fail('filtered_rebuild_operand_disagrees')
    return True


def _filtered_abc_source(view, method):
    """Sample a bounded serialized ABC through the current method's source owner."""
    if not _filtered_rebuild_profile(method):
        return None
    declaration = method['dispatch']['declaration']
    file, slot = (number(declaration[key]) for key in ('abc_file', 'abc_file_owner_slot'))
    original = OriginalABC(view.read, build_id=BUILD_ID, module_base=view.base,
                           abc_file=file, file_owner_slot=slot, max_reads=MAX_READS,
                           max_seconds=MAX_SECONDS)
    start, length = original.source_start, original.source_length
    receipt = method['original_file']
    if ((receipt['abc_file'], receipt['file_owner_slot'], receipt['abc'], receipt['serialized_source'],
         receipt['serialized_source_start'], receipt['serialized_source_length']) !=
            (hex(file), hex(slot), hex(original.abc), hex(original.source), hex(start), length)):
        _fail('filtered_rebuild_original_source_disagrees')
    if length > MAX_FILTERED_ABC_BYTES:
        return {'state': 'serialized_abc_source_exceeds_research_bound', 'length': length}
    chunks = (length + FILTERED_ABC_CHUNK_BYTES - 1) // FILTERED_ABC_CHUNK_BYTES
    # Every new dependency is read once here and again by the existing local
    # reverse recheck. Count earlier module reads conservatively as well.
    if 2 * (view.count + chunks) > view.maximum:
        return {'state': 'serialized_abc_source_exceeds_remaining_read_budget', 'length': length}

    body = method['original_body']
    code = bytes.fromhex(body['code_hex'])
    offset = number(body['code']) - start
    if not 4 <= offset <= length - len(code):
        _fail('filtered_rebuild_code_outside_serialized_source')
    digest, span = hashlib.sha256(), original.source_end - original.source
    owner_slot = original.abc + 0x180
    for position in range(0, length, FILTERED_ABC_CHUNK_BYTES):
        size = min(FILTERED_ABC_CHUNK_BYTES, length - position)
        raw = view.read(start + position, size, owner_slot, original.source, span)
        if position == 0 and raw[:4] != b'\x10\0\x2e\0':
            _fail('filtered_rebuild_serialized_version_changed')
        left, right = max(position, offset), min(position + size, offset + len(code))
        if left < right and raw[left - position:right - position] != code[left - offset:right - offset]:
            _fail('filtered_rebuild_serialized_code_changed')
        digest.update(raw)
    return {'state': 'serialized_abc_source_sampled', 'length': length,
            'sha256': digest.hexdigest(), 'file': hex(file), 'file_owner_slot': hex(slot),
            'abc': hex(original.abc), 'source_owner': hex(original.source),
            'source_owner_slot': hex(owner_slot), 'source_owner_span': span, 'start': hex(start),
            'chunk_bytes': FILTERED_ABC_CHUNK_BYTES, 'chunks': chunks,
            'current_method_id': body['method_id'], 'current_method_code_offset': offset,
            'current_method_code_length': len(code), 'current_method_code_sha256': body['code_sha256'],
            'raw_storage': 'native_read_transcript_only', 'caller_native_end_required': True,
            'rebuild_call_target_verified': False, 'filtered_item_order_verified': False,
            'product_eligible': False}


def _filtered_field(view, vlist, chain, method):
    checked = _verified_instructions(method)
    if checked is None:
        return None
    decoded, symbols = checked
    header = method['original_body']['header']
    if ([row['name'] for row in decoded] !=
            ['getlocal0', 'pushscope', 'getlocal0', 'getproperty', 'returnvalue'] or
            (header['max_stack'], header['local_count'], header['max_scope_depth'] - header['init_scope_depth'])
            != (1, 1, 1)):
        return None
    symbol = symbols[3].get('multiname', {})
    if symbol.get('index') != decoded[3]['operands'][0]:
        _fail('filtered_field_operand_index_disagrees')
    if (symbol.get('string', {}).get('text') != '_filteredItems'
            or symbol.get('original_namespace', {}).get('native_kind') != 3
            or symbol.get('original_namespace', {}).get('uri_text') != ''):
        return None
    declaration = method['dispatch']['declaration']
    qname = _resolve(view, declaration, [(_symbol(symbols[3], '_filteredItems'), '_filteredItems', 3, '')])['_filteredItems']
    binding, = _exact_rows(view, chain, qname, '_filteredItems', (3,))
    raw_binding = bytes.fromhex(binding['raw_hex'])
    if (number(binding['slot_container']) != number(declaration['traits']) + 0x28
            or struct.unpack_from('<Q', raw_binding, 40)[0] != number(declaration['abc_file'])):
        _fail('filtered_field_declaring_owner_disagrees')
    result, raw = _read_route_field(view, vlist, (binding, qname['namespace']), 8)
    pointer, = struct.unpack('<Q', raw)
    result.update(state='current_owned_filtered_reference', reference_raw=hex(pointer), qname=qname,
                  declared_and_actual_instance_traits_match=None, native_storage_type_candidate=None)
    if not pointer:
        return result
    _ptr(pointer, 'filtered_container')
    descriptor = struct.unpack_from('<Q', raw_binding, 32)[0]
    if pointer in (vlist['as3'], vlist['traits'], descriptor):
        _fail('filtered_container_owner_alias')
    anchor = result['read_tuple'][0]
    target = view.read(pointer, 0x30, anchor, pointer, 0x30)
    vt = struct.unpack_from('<Q', target)[0] - view.base
    traits = struct.unpack_from('<Q', target, 0x28)[0]
    result.update(target_header_hex=target.hex(), target_vtable_rva_candidate=hex(vt),
                  target_traits_pointer_candidate=hex(traits), declared_type_pointer=hex(descriptor))
    profile = CONTAINERS.get(vt)
    if descriptor and profile is not None and profile[0] in ('Array', 'Vector$object'):
        _ptr(descriptor, 'filtered_declared_traits')
        _ptr(traits, 'filtered_actual_traits')
        descriptor_slot = number(binding['row_address']) + 32
        if view.q(descriptor, descriptor_slot, descriptor, 0xe0) == view.base + CLASS_TRAITS_VTABLE:
            declared = view.q(descriptor + 0xd8, descriptor_slot, descriptor, 0xe0)
            result['declared_instance_traits_pointer'] = hex(declared)
            result['declared_and_actual_instance_traits_match'] = declared == traits
            if (declared == traits and view.q(traits, pointer + 0x28, traits, 0x48) == view.base + profile[1]
                    and (profile[2] is None
                         or view.q(pointer + 0x40, anchor, pointer, 0x78) == view.base + profile[2])):
                result['native_storage_type_candidate'] = profile[0]
    return result


def _route_method(view, item, chain, qname, name, kinds, declaring_class, file, code, header, budget, *, binding=None):
    if binding is None:
        binding, = _exact_rows(view, chain, qname, name, kinds)
    if (binding['storage_kind'] not in kinds or
            tuple(number(binding[k]) for k in ('name_node', 'namespace_pointer')) !=
            tuple(map(number, _qname_identity(qname)))):
        _fail('provider_route_current_binding_disagrees:' + name)
    table, dispatch = _dispatch(view, item['traits'], item['as3'], chain, binding)
    declaration = dispatch['declaration']
    if (declaration['class']['qualified_name'] != declaring_class or
            declaration['abc_file'] != file or dispatch['row_abc_file'] != file or
            number(binding['slot_container']) != number(declaration['traits']) + 0x28):
        _fail('provider_route_declaring_owner_disagrees:' + name)
    if len(code) > budget:
        _fail('combined_code_budget_exhausted')
    method = _original(view, dispatch, budget)
    body = method['original_body']
    checked = _verified_instructions(method)
    if (checked is None or bytes.fromhex(body['code_hex']) != code or
            tuple(body['header'][key] for key in
                  ('max_stack', 'local_count', 'init_scope_depth', 'max_scope_depth')) != header):
        _fail('provider_route_original_profile_changed:' + name)
    return {'binding': binding, 'method_table': table, 'method': method}, {r['offset']: r for r in checked[1]}


def _route_operand(row, name, kind, uri):
    symbol = _symbol(row, name, kind=kind, uri=uri)
    if symbol['index'] != row['operands'][0]:
        _fail('provider_route_operand_disagrees:' + name)
    return symbol, name, kind, uri


def _route_field(view, item, chain, qname, name, kind, declaration, width):
    binding, = _exact_rows(view, chain, qname, name, (kind,))
    if (number(binding['slot_container']) != number(declaration['traits']) + 0x28 or
            struct.unpack_from('<Q', bytes.fromhex(binding['raw_hex']), 40)[0] != number(declaration['abc_file'])):
        _fail('provider_route_field_declaring_owner_disagrees:' + name)
    return _read_route_field(view, item, (binding, qname['namespace']), width)


def _renderer_data_route(view, visible, file, declaration, budget):
    rows = visible['rows']
    if len({row['row']['traits'] for row in rows}) != 1:
        _fail('provider_route_renderer_traits_heterogeneous')
    item = {key: number(rows[0]['row'][key]) for key in ('as3', 'owner_slot', 'traits', 'display')}
    chain = _containers(view, item['traits'], item['as3'])
    # The inspected 46.16 ABC fixes the QName seed used by MenuBase's
    # getItemRendererDataIndex. Resolve the *current* pool and cache, then
    # obtain the MethodTable index from the current interface row.
    original = OriginalABC(view.read, build_id=BUILD_ID, module_base=view.base,
        abc_file=number(file), file_owner_slot=number(declaration['abc_file_owner_slot']),
        max_reads=MAX_READS, max_seconds=MAX_SECONDS)
    symbol = original.multiname(179)
    # OriginalABC keeps the serialized string index in its nested record;
    # the existing current-QName resolver expects the same index at top level.
    symbol['string_id'] = symbol['string']['index']
    symbol['original_namespace'] = original.namespace(symbol['namespace_id'])
    interface = _resolve(view, declaration, [(symbol, 'getData', 0, RENDERER_DATA_URI)])['getData']
    method, ops = _route_method(view, item, chain, interface, 'getData', (11,),
        'core.components::Button', file, RENDERER_GET_DATA, (1, 1, 11, 12), budget)
    origin = method['method']['dispatch']['declaration']
    qname = _resolve(view, origin, [_route_operand(ops[3], '_data', 1, BUTTON_DATA_URI)])['_data']
    field, = _exact_rows(view, chain, qname, '_data', (2,))
    if (number(field['slot_container']) != number(origin['traits']) + 0x28 or
            struct.unpack_from('<Q', bytes.fromhex(field['raw_hex']), 40)[0] != number(file)):
        _fail('provider_route_renderer_data_declaration_disagrees')
    for row in rows:
        bound = row['data'].get('binding')
        if bound is None or any(bound[k] != field[k] for k in ('row_address', 'slot_container', 'raw_hex')):
            _fail('provider_route_renderer_data_binding_disagrees')
    return {**method, 'interface_qname': interface, 'data_binding': field, 'data_qname': qname}


def _map_source_rows(container, visible, selection):
    if container['state'] != 'source_dense_objects_observed':
        return {'state': 'provider_source_sequence_unavailable'}
    if (type(selection.get('length')) is not int or selection['length'] != 1 or
            type(selection.get('getter_result_candidate')) is not int):
        return {'state': 'single_selection_unavailable'}
    objects = [number(value) for value in container['elements']]
    if len(set(objects)) != len(objects):
        return {'state': 'provider_source_contains_duplicate_models'}
    index = selection['getter_result_candidate']
    if not 0 <= index < len(objects):
        return {'state': 'selected_index_outside_provider_source'}
    positions = {value: i for i, value in enumerate(objects)}
    row_positions = []
    address, size = container['elements_read'][:2]
    for row in visible['rows']:
        data = row['data']
        key = data.get('read_tuple')
        if key is None:
            return {'state': 'visible_data_value_unavailable'}
        if key[0] < address + size and address < key[0] + key[1]:
            _fail('provider_source_aliases_visible_data_storage')
        model = _strong_object(bytes.fromhex(data['raw_hex']))
        if model not in positions:
            return {'state': 'visible_model_not_in_provider_source'}
        row_positions.append(positions[model])
    if len(set(row_positions)) != len(row_positions):
        return {'state': 'visible_roster_contains_duplicate_models'}
    selected = row_positions.index(index) if index in row_positions else None
    return {'state': 'source_selected_visible_model_candidate' if selected is not None else 'selected_model_not_visible',
            'visible_source_indices': row_positions, 'selected_source_index': index,
            'selected_visible_index_candidate': selected}


def _provider_filtered_cache(view, vlist, chain, method, source_pointer, source_array):
    """Check the cache of the already verified MenuBase getter."""
    declaration = method['dispatch']['declaration']
    ops = {row['offset']: row for row in method['instruction_symbols']['instructions']}
    invalid_name, cache_name = '_filteredItemsInvalid', '_filteredItems'
    try:
        invalid_qname = _resolve(view, declaration, [
            _route_operand(ops[8], invalid_name, 1, FILTERED_REBUILD_URI)])[invalid_name]
        invalid, flag = _route_field(view, vlist, chain, invalid_qname, invalid_name, 5, declaration, 1)
        if flag == b'\x01':
            return {'state': 'invalid', 'invalid_flag': invalid}
        if flag != b'\x00':
            _fail('provider_route_filtered_flag_noncanonical')
        cache_qname = _resolve(view, declaration, [
            _route_operand(ops[30], cache_name, 3, '')])[cache_name]
        cache, raw = _route_field(view, vlist, chain, cache_qname, cache_name, 3, declaration, 8)
        result = {'invalid_flag': invalid, 'reference': cache}
        pointer, = struct.unpack('<Q', raw)
        if pointer == 0:
            return {**result, 'state': 'null'}
        if pointer != source_pointer:
            return {**result, 'state': 'distinct_source'}
        key = (pointer, 0x30, cache['read_tuple'][0], pointer, 0x30)
        header = view.read(*key)
        if header.hex() != source_array['target_header_hex']:
            _fail('provider_route_filtered_source_target_changed')
        return {**result, 'state': 'same_current_source_array', 'target_header_read': key,
                'target_header_hex': header.hex()}
    except ValueError as error:
        reason = str(error)
        if reason == 'focus_domain_read_limit':
            return {'state': 'remaining_read_budget'}
        if reason in ('dropdown_expansion_namespace_cache_unmaterialized',
                      'current_home_select_predicate_exact_dispatch_ambiguous:' + invalid_name,
                      'current_home_select_predicate_exact_dispatch_ambiguous:' + cache_name):
            return {'state': 'current_binding_unresolved', 'reason': reason}
        raise


def _provider_selection_source(view, module, vlist, chain, method, selection, provider, visible, budget):
    result = {'state': 'provider_route_unsupported', 'selected': None, 'actual_invocation_verified': False,
              'property_lookup_verified': False, 'selection_to_visible_roster_verified': False,
              'product_eligible': False}
    if (not _filtered_rebuild_profile(method) or provider.get('target_class') is None or
            provider['target_class']['qualified_name'] != COLLECTION_CLASS or
            provider.get('target_native_parent') != 'flash.events::EventDispatcher'):
        return result
    declaration = method['dispatch']['declaration']
    file = declaration['abc_file']
    budget -= len(FILTERED_REBUILD)
    maximum = view.maximum
    # Keep exact space for the existing uncached reverse pass, including module
    # reads. A bounded diagnostic prefix remains part of that pass.
    view.maximum = maximum // 2
    try:
        ops = {row['offset']: row for row in method['instruction_symbols']['instructions']}
        qname = _resolve(view, declaration, [_route_operand(
            ops[17], '__getFilteredItems', 1, FILTERED_REBUILD_URI)])['__getFilteredItems']
        rebuild, ops = _route_method(view, vlist, chain, qname, '__getFilteredItems', (11,),
            FILTERED_REBUILD_CLASS, file, FILTERED_PROVIDER, (1, 1, 11, 12), budget)
        result['rebuild'] = {**rebuild, 'qname': qname}
        budget -= len(FILTERED_PROVIDER)
        origin = rebuild['method']['dispatch']['declaration']
        specs = [_route_operand(ops[offset], '_dataProvider', 1, FILTERED_REBUILD_URI) for offset in (3, 14)]
        if specs[0] != specs[1]:
            _fail('provider_route_repeated_reference_disagrees')
        qnames = _resolve(view, origin, [specs[0], _route_operand(ops[17], 'source', 0, COLLECTION_SOURCE_URI)])
        result['interface_source_qname'] = qnames['source']
        binding, raw = _route_field(view, vlist, chain, qnames['_dataProvider'], '_dataProvider', 3, origin, 8)
        if (binding['binding']['row_address'] != provider['binding']['row_address'] or
                binding['read_tuple'] != provider['read_tuple'] or raw.hex() != provider['raw_hex']):
            _fail('provider_route_existing_reference_disagrees')
        address = _ptr(struct.unpack('<Q', raw)[0], 'provider_route_collection')
        target = {'as3': address, 'owner_slot': binding['read_tuple'][0],
                  'traits': number(provider['target_traits_pointer_candidate'])}
        target_chain = _containers(view, target['traits'], target['as3'])
        source_rows = _length_rows(view, target_chain, qnames['source'])
        result['source_interface_rows'] = source_rows
        getters = [row for row in source_rows if row['storage_kind'] in (12, 14)]
        if (len(getters) != 1 or len(source_rows) > 2 or
                any(row['storage_kind'] not in (12, 13, 14) for row in source_rows)):
            return {**result, 'state': 'provider_route_current_getter_unresolved'}
        getter, ops = _route_method(view, target, target_chain, qnames['source'], 'source', (12, 14),
            COLLECTION_CLASS, file, SOURCE_GETTER, (1, 1, 5, 6), budget, binding=getters[0])
        result['source_getter'] = getter
        budget -= len(SOURCE_GETTER)
        origin = getter['method']['dispatch']['declaration']
        qname = _resolve(view, origin, [_route_operand(ops[3], '_source', 3, '')])['_source']
        field, raw = _route_field(view, target, target_chain, qname, '_source', 3, origin, 8)
        result['source_field'] = {**field, 'qname': qname}
        pointer = struct.unpack('<Q', raw)[0]
        if pointer == 0:
            return {**result, 'state': 'provider_source_array_null'}
        _ptr(pointer, 'provider_route_array')
        row = field['binding']
        descriptor = _ptr(struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 32)[0], 'provider_array_type')
        anchor = number(row['row_address']) + 32
        if view.q(descriptor, anchor, descriptor, 0xe0) != view.base + CLASS_TRAITS_VTABLE:
            return {**result, 'state': 'provider_source_declared_type_unreviewed'}
        declared = view.q(descriptor + 0xd8, anchor, descriptor, 0xe0)
        if pointer in (address, vlist['as3'], target['traits'], descriptor, declared):
            _fail('provider_route_array_owner_alias')
        container = _selection_container(view, module, pointer, field['read_tuple'][0], declared,
            selection['qnames']['length'], {'state': 'provider_source_layout_unreviewed'}, objects=True)
        result['source_array'] = container
        if container['state'] != 'source_dense_objects_observed':
            return {**result, 'state': 'provider_source_sequence_unavailable'}
        result['renderer_data'] = _renderer_data_route(view, visible, file, origin, budget)
        mapped = _map_source_rows(container, visible, selection)
        if mapped['state'] == 'source_selected_visible_model_candidate':
            result['filtered_source_cache'] = _provider_filtered_cache(view, vlist, chain, method, pointer, container)
        return {**result, **mapped}
    except ValueError as error:
        reason = str(error)
        if reason in ('focus_domain_read_limit', 'current_training_list_impl_selection_module_read_budget'):
            return {**result, 'state': 'provider_route_remaining_read_budget'}
        if (reason == 'dropdown_expansion_namespace_cache_unmaterialized' or
                reason.startswith('current_home_select_predicate_exact_dispatch_ambiguous:')):
            return {**result, 'state': 'provider_route_current_binding_unresolved', 'reason': reason}
        raise
    finally:
        view.maximum = maximum


def _filtered_selection_source(view, vlist, chain, declarations, selection, base, budget, *, bulk=True):
    result = {'state': 'selected_item_route_unreviewed', 'method': None, 'filtered_field': None,
              'filtered_item_order_verified': False, 'selected_item_value': None,
              'actual_invocation_verified': False, 'property_lookup_verified': False}
    item = declarations['getSelectedItem'].get('method')
    if item is None or bytes.fromhex(item['original_body']['code_hex']) != SELECTED_ITEM:
        return result
    checked = _verified_instructions(item)
    header = item['original_body']['header']
    if checked is None or tuple(header[k] for k in ('max_stack', 'local_count', 'init_scope_depth', 'max_scope_depth')) != (2, 1, 4, 5):
        return result
    rows = {row['offset']: row for row in checked[1]}
    if any(rows[offset].get('multiname', {}).get('index') != rows[offset]['operands'][0]
           for offset in (3, 16, 19, 24, 28)):
        _fail('selected_item_operand_index_disagrees')
    getter = _symbol(rows[3], 'getSelectedIndex', kind=0)
    if (getter != _symbol(rows[24], 'getSelectedIndex', kind=0)
            or rows[28]['multiname'] != selection['late_index_multiname_raw']
            or base.get('equals_current_vlist') is not True):
        return result
    declaration = item['dispatch']['declaration']
    specs = [(getter, 'getSelectedIndex', 0, ''), (_symbol(rows[16], '_base'), '_base', 3, ''),
             (_symbol(rows[19], 'getFilteredItems', kind=5, uri=FILTERED_NAMESPACE),
              'getFilteredItems', 5, FILTERED_NAMESPACE)]
    try:
        qnames = _resolve(view, declaration, specs)
    except ValueError as error:
        if str(error) != 'dropdown_expansion_namespace_cache_unmaterialized':
            raise
        result['state'] = 'selected_item_runtime_namespace_unmaterialized'
        return result
    if (_qname_identity(qnames['getSelectedIndex']) != _qname_identity(selection['qnames']['getSelectedIndex'])
            or _qname_identity(qnames['_base']) != (base['binding']['name_node'], base['namespace']['address'])):
        _fail('selected_item_existing_owner_qname_disagrees')
    binding, = _exact_rows(view, chain, qnames['getFilteredItems'], 'getFilteredItems', (11,))
    table, dispatch = _dispatch(view, vlist['traits'], vlist['as3'], chain, binding)
    filtered = dispatch['declaration']
    if (number(binding['slot_container']) != number(filtered['traits']) + 0x28
            or dispatch['row_abc_file'] != filtered['abc_file'] or filtered['abc_file'] != declaration['abc_file']):
        _fail('filtered_method_declaring_owner_disagrees')
    if budget <= 0:
        _fail('combined_code_budget_exhausted')
    method = _original(view, dispatch, budget)
    field = _filtered_field(view, vlist, chain, method)
    source = _filtered_abc_source(view, method) if bulk else None
    result.update(state='current_filtered_reference_observed' if field is not None else 'current_filtered_method_original_observed',
                  selected_item_operand_qnames=qnames, method=method, binding=binding, method_table=table,
                  filtered_field=field)
    if source is not None:
        result['serialized_abc'] = source
    return result


def _selection_route(view, packet, vlist, vlist_chain, vlist_declaration, target, methods, selection, visible, budget,
                     *, provider_selection=False, module=None):
    chain = _containers(view, target['traits'], target['as3'])
    declarations, budget = _selection_route_methods(view, target, chain, methods, selection, budget,
                                                    provider_selection=provider_selection)
    entry = _current_catalog_row(view, chain, target['catalog'], '_base', 3)
    base = {'state': 'current_named_base_slot_unavailable', 'equals_current_vlist': None}
    if entry is not None:
        binding, namespace = entry
        private_namespace = selection['qnames']['_selectedIndices']['namespace']['address']
        abc_file = methods['getSelectedIndex']['method']['dispatch']['declaration']['abc_file']
        if (namespace['address'] == private_namespace and
                number(binding['slot_container']) == target['traits'] + 0x28 and
                struct.unpack_from('<Q', bytes.fromhex(binding['raw_hex']), 40)[0] == number(abc_file)):
            base, raw = _read_route_field(view, target, entry, 8)
            value = struct.unpack('<Q', raw)[0]
            equals = value == vlist['as3']
            if equals:
                owner = base['read_tuple'][0]
                if (view.q(value, owner, value, 0x90) - view.base not in (0x4e15b00, 0x4e15998)
                        or view.q(value + 0x28, owner, value, 0x90) != vlist['traits']
                        or view.q(value + 0x88, owner, value, 0x90) != vlist['display']):
                    _fail('selection_route_base_vlist_identity_disagrees')
            base.update(state='current_owned_base_reference', reference_raw=hex(value), equals_current_vlist=equals)
    provider = _read_selection_provider(view, vlist, vlist_chain, packet, vlist_declaration)
    rows = _read_visible_data(view, packet, vlist, vlist_chain, visible)
    filtered = _filtered_selection_source(view, vlist, vlist_chain, declarations, selection, base, budget,
                                          bulk=not provider_selection)
    result = {'kind': 'current_training_selection_route_research', 'base_reference': base,
              'selection_methods': declarations, 'data_provider': provider, 'visible_rows': rows,
              'filtered_selection_source': filtered,
              'data_provider_item_order_verified': False, 'selection_to_visible_roster_verified': False,
              'selected': None, 'property_lookup_verified': False, 'actual_invocation_verified': False,
              'caller_uncached_recheck_required': True, 'caller_native_end_required': True,
              'product_eligible': False}
    if provider_selection and filtered['method'] is not None:
        result['provider_selection'] = _provider_selection_source(view, module, vlist, vlist_chain,
            filtered['method'], selection, provider, rows, budget)
    return result


def read_training_list_impl(packet, vlist, *, _visible_rows=None, _provider_selection=False):
    """Use the typed VList already owned by this open registered menu walk."""
    io = packet.io
    session, packet_id, phase = io.session, io.session.packet_id, io.phase
    if (type(_provider_selection) is not bool or
            type(packet_id) is not int or packet_id <= 0 or session.build_id != BUILD_ID or
            session.module_base != packet.base or phase != 'discovery' or packet.class_name(vlist) != LIST_CLASS):
        _fail('current_registered_vlist_required')

    def current():
        if io.session is not session or type(session.packet_id) is not int or session.packet_id != packet_id or io.phase != PHASE:
            _fail('packet_changed')

    def read(*request):
        current()
        raw = io.read(*request)
        current()
        return raw

    io.phase = PHASE
    try:
        view = _LinkReads(read, packet.base, MAX_READS, MAX_SECONDS, current=current)
        if _provider_selection and _visible_rows is not None:
            # The provider route reserves half for its local reverse pass.
            # Every uncached request still goes through the outer packet budget.
            view.maximum = MAX_PROVIDER_SELECTION_READS
        module_samples = {}

        def read_module(rva, size):
            current()
            view.deadline()
            if view.count >= view.maximum:
                _fail('selection_module_read_budget')
            view.count += 1
            raw = io.module_read(rva, size)
            current()
            view.deadline()
            if type(raw) is not bytes or len(raw) != size or module_samples.setdefault((rva, size), raw) != raw:
                _fail('selection_module_bytes_changed')
            return raw

        s, owner, traits = (vlist[k] for k in ('as3', 'owner_slot', 'traits'))
        if (view.q(s, owner, s, 0x90) - view.base not in (0x04e15b00, 0x04e15998) or
                view.q(s + 0x28, owner, s, 0x90) != traits or view.q(s + 0x88, owner, s, 0x90) != vlist['display']):
            _fail('current_vlist_identity_changed')
        chain = _containers(view, traits, s)
        _, _, wrapper, _ = _find_row(view, chain, SETTER)
        table, dispatch = _dispatch(view, traits, s, chain, wrapper)
        original = _original(view, dispatch, len(VLIST_SETTER))
        field_symbol, setter_symbol = _wrapper_operands(original)
        qnames = _resolve(view, dispatch['declaration'], [
            (field_symbol, '_listImpl', 3, ''), (setter_symbol, 'setSelectedIndex', 0, ''),
        ])
        field, = _exact_rows(view, chain, qnames['_listImpl'], '_listImpl', (3,))
        declaration = dispatch['declaration']
        offset = field['offset_or_index']
        if (not 0x90 <= offset <= 4088 or offset % 8 or
                number(field['slot_container']) != number(declaration['traits']) + 0x28 or
                int.from_bytes(bytes.fromhex(field['raw_hex'])[40:48], 'little') != number(declaration['abc_file'])):
            _fail('vlist_impl_field_owner_or_storage_unsupported')
        target = discover_object(view.read, build_id=BUILD_ID, module_base=view.base, owner_slot=s + offset,
                                 owner_read=(owner, s, offset + 8), include_methods=True)
        if target['as3'] == s:
            _fail('vlist_impl_self_alias')
        methods = selection = route = None
        if target['state'] == 'object':
            methods, selection, budget = _collect_target(view, read_module, target, qnames['setSelectedIndex'],
                                                  MAX_CODE_BYTES - len(VLIST_SETTER))
            if selection is not None and _visible_rows is not None:
                route = _selection_route(view, packet, vlist, chain, declaration, target, methods,
                                         selection, _visible_rows, budget, provider_selection=_provider_selection,
                                         module=read_module)
        view.finish()
        for key in reversed(tuple(module_samples)):
            read_module(*key)
        current()
        return {'kind': 'current_training_list_impl_research', 'state': target['state'],
                'native_packet_id': packet_id, 'read_count': view.count,
                'vlist': packet.describe(vlist), 'vlist_method_table': table,
                'vlist_setter': {**original, 'binding': wrapper}, 'vlist_impl_binding': field,
                'operand_qnames': qnames, 'implementation': target, 'methods': methods,
                **({'selection_storage': selection} if selection is not None else {}),
                **({'selection_route': route} if route is not None else {}),
                'all_dependencies_rechecked': True, 'product_eligible': False,
                'selected': None, 'actual_invocation_verified': False,
                'property_lookup_verified': False, 'native_end_verified': False}
    finally:
        io.phase = phase
