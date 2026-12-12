"""Bounded current QName method lookup and original ABC research.

Read all current SlotInfo row tables for ancestry and ambiguity, while only
decoding the requested name and reading its one MethodTable value. This is a
receiver-metadata diagnostic. The caller must separately bind an invoking
ABC operand to the runtime QName before interpreting the handler's behavior.
"""
import struct

from native.as3_catalog import BUILD_ID, decode_slot_rows, qualified_class_name
from native.current_object_methods import FILELESS_DISPATCH_EVIDENCE, _containers, _number
from native.current_object_original_abc import _selectors, read_current_object_original_abc
from native.focus_manager_domain import DomainReader, _ptr


def _fail(reason):
    raise ValueError('current_named_method_' + reason)


def _find_row(view, chain, selector):
    requested_name = selector['name']
    name_length = len(requested_name.encode('utf-8'))
    groups, matches = [], []
    for group in chain:
        container, rows, count = (group[key] for key in ('address', 'rows', 'count'))
        size = count * 64
        raw = b''.join(view.read(rows + offset, min(4096, size - offset), container + 16, rows, size)
                       for offset in range(0, size, 4096))
        groups.append({'address': hex(container), 'base_index': group['base_index'],
                       'parent_container': hex(group['parent']), 'slot_array': hex(rows), 'own_count': count})
        for row in decode_slot_rows(raw, group['base_index']):
            name_node = row['name_node']
            if not name_node:
                continue
            address = rows + row['relative_index'] * 64
            length = struct.unpack('<I', view.read(name_node + 32, 4, address, name_node, 40))[0]
            if length != name_length or view.string(name_node, address)['text'] != requested_name:
                continue
            namespace = view.namespace(row['namespace_pointer'], address + 24)
            if (namespace['kind_low4'] != selector['namespace_kind_low4'] or
                    namespace['uri']['text'] != selector['namespace_uri']):
                continue
            row.update(name=requested_name, name_node=hex(name_node), row_address=hex(address),
                       namespace_pointer=hex(row['namespace_pointer']))
            matches.append((container, row, namespace))
    if len(matches) != 1:
        _fail('exact_qname_not_unique')
    container, row, namespace = matches[0]
    if row['storage_kind'] != selector['storage_kind']:
        _fail('qname_storage_mismatch')
    return groups, container, row, namespace


def _dispatch(view, traits, instance, chain, row, *, _class_reader=None):
    table = _ptr(view.q(traits + 0xb8, instance + 0x28, traits, 0xf0), 'method_table')
    backlink, values, count = struct.unpack('<3Q', view.read(table, 24, traits + 0xb8, table, 24))
    index = row['offset_or_index']
    if backlink != traits or not 0 <= index < count <= 2048:
        _fail('method_table_bounds_or_backlink')
    _ptr(values, 'method_values')
    address = values + 32 * index
    raw = view.read(address, 32, table + 8, values, count * 32)
    if struct.unpack_from('<I', raw)[0] != 6:
        _fail('current_script_method_required')
    method_id, unused, declaring = struct.unpack_from('<IIQ', raw, 16)
    if declaring + 0x28 not in {group['address'] for group in chain}:
        _fail('declaring_traits_not_current_ancestor')
    declaring_slot = address + 24
    view.typed(declaring, declaring_slot, 0xf0, 'instance_traits')
    reader = qualified_class_name if _class_reader is None else _class_reader
    cls = reader(view.read, build_id=BUILD_ID, module_base=view.base,
                               traits=declaring, traits_owner_slot=declaring_slot)
    glob = view.q(declaring + 0xe8, declaring_slot, declaring, 0xf0)
    view.typed(glob, declaring + 0xe8, 0x30, 'class')
    gt = view.q(glob + 0x28, declaring + 0xe8, glob, 0x30)
    view.typed(gt, glob + 0x28, 0x108, 'class_object_traits')
    file = view.q(gt + 0x100, glob + 0x28, gt, 0x108)
    view.typed(file, gt + 0x100, 0x148, 'file')
    row_file = struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 40)[0]
    if row_file and row_file != file:
        _fail('row_and_dispatch_file_mismatch')
    return {'address': hex(table), 'values': hex(values), 'count': count}, {
        'state': 'current_abc_method_id_metadata', 'declaring_relationship_verified': True,
        'metadata_index': index, 'metadata_index_value_address': hex(address), 'metadata_index_value_hex': raw.hex(),
        'method_id': method_id, 'unused_upper_dword': unused, 'declaring_traits': hex(declaring),
        'row_abc_file': hex(row_file),
        'row_dispatch_relationship': ('matching_nonzero_abc_file' if row_file else
                                      'fileless_row_current_ancestor_kind6_dispatch'),
        'fileless_dispatch_evidence': None if row_file else dict(FILELESS_DISPATCH_EVIDENCE),
        'declaration': {'traits': hex(declaring), 'owner_slot': hex(declaring_slot), 'class': cls,
                        'global_object': hex(glob), 'global_traits': hex(gt), 'abc_file': hex(file),
                        'abc_file_owner_slot': hex(gt + 0x100)}}


def read_current_named_original_method(io, *, build_id, module_base, item, expected_class, selector,
                                       max_reads=1800, max_seconds=3):
    """Read one selected current method from the caller's typed display item.

    No current method index, address, or ancestry prefix is selected by the
    caller. The native packet must remain open in an uncached phase. The
    return still requires the caller's current root/owner recheck and native
    end. Even a full body does not establish current input availability.
    """
    session, packet_id = io.session, io.session.packet_id
    if build_id != BUILD_ID or session.build_id != build_id or session.module_base != module_base:
        _fail('unsupported_build_or_module')
    if type(max_reads) is not int or not 1 <= max_reads <= 1800:
        _fail('read_limit_invalid')
    selection, = _selectors([selector])

    def current():
        if (type(packet_id) is not int or packet_id <= 0 or io.session is not session or
                session.packet_id != packet_id or io.phase == 'discovery'):
            _fail('open_uncached_packet_required')

    def read(*args):
        current()
        value = io.read(*args)
        current()
        return value

    view = DomainReader(read, module_base, max_reads, max_seconds)
    s, slot, t, d = (_ptr(_number(item[key]), key) for key in ('as3', 'owner_slot', 'traits', 'display'))
    if (view.q(s, slot, s, 0x90) - module_base not in (0x04e15b00, 0x04e15998) or
            view.q(s + 0x28, slot, s, 0x90) != t or view.q(s + 0x88, slot, s, 0x90) != d):
        _fail('current_item_changed')
    bridge_index = view.read(d + 0x6d, 1, s + 0x88, d, 0xe8)[0]
    if (view.q(d, s + 0x88, d, 0xe8) != module_base + 0x04def008 or
            not bridge_index or bridge_index * 4 + 32 > 0x500):
        _fail('current_display_type_or_bridge_invalid')
    vt, weak, strong, backlink = struct.unpack('<4Q', view.read(d + bridge_index * 4, 32, s + 0x88, d, 0x500))
    if vt != module_base + 0x04df30e0 or backlink != d or (strong or weak) != s:
        _fail('current_display_bridge_disagrees')
    cls = qualified_class_name(view.read, build_id=build_id, module_base=module_base,
                               traits=t, traits_owner_slot=s + 0x28)
    if cls['qualified_name'] != expected_class:
        _fail('current_class_changed')
    chain = _containers(view, t, s)
    groups, container, row, namespace = _find_row(view, chain, selection)
    table, method = _dispatch(view, t, s, chain, row)
    method.update(binding=row, slot_container=hex(container), namespace=namespace,
                  qname={**{key: selection[key] for key in ('name', 'namespace_kind_low4', 'namespace_uri')},
                         'namespace_address': namespace['address']})
    identity = {key: hex(value) for key, value in zip(('as3', 'owner_slot', 'traits', 'display'), (s, slot, t, d))}
    metadata = {'build_id': build_id, 'kind': 'current_display_object_method_metadata', 'source': 'native_research',
                'product_eligible': False, 'item': identity,
                'class': cls, 'catalog': {'containers': groups}, 'method_table': table, 'methods': [method],
                'selected_method_containers': [hex(container)], 'full_slot_ancestry_verified': True,
                'display_bridge_roundtrip_verified': True, 'all_callback_dependencies_rechecked': True}
    # The existing original reader independently rechecks the concrete
    # display bridge, selected row/dispatch and its serialized original.
    view.finish()
    if view.count >= max_reads:
        _fail('read_limit')

    def read_original(*args):
        view.deadline()
        return read(*args)

    original = read_current_object_original_abc(read_original, build_id=build_id, module_base=module_base,
        metadata=metadata, selectors=[selection], max_reads=max_reads - view.count, max_seconds=max_seconds)
    view.deadline()
    original.update(native_packet_id=packet_id, read_count=view.count + original['read_count'],
                    method_selection_strategy='all_current_ancestry_rows_one_exact_qname',
                    caller_interface_qname_identity_verified=False)
    return original
