"""Opt-in current registered-root metadata; no product authority."""
from native.control_options_probe import ControlOptionsPacket
from native.current_menu_probe import BUILD_ID, number
from native.current_object_methods import read_current_object_methods


def _owned_string(graph, item, name):
    """Read a named stored string, without treating it as displayed text."""
    offset = graph.binding(item['traits'], item['as3'], name, 'string_node')
    slot = item['as3'] + offset
    node = int.from_bytes(graph.io.read(slot, 8, item['owner_slot'], item['as3'], offset + 8), 'little')
    result = {'name': name, 'storage': 'string_node', 'owner_slot': hex(slot),
              'node': hex(node), 'value': None, 'displayed_text_verified': False,
              'product_eligible': False}
    if not node:
        return {**result, 'state': 'stored_null'}
    if node & 7:
        raise ValueError('root_metadata_string_node_unaligned')
    header = graph.io.read(node, 40, slot, node, 40)
    pointer = int.from_bytes(header[:8], 'little')
    count = int.from_bytes(header[32:36], 'little')
    if count > 131072 or count and not pointer:
        raise ValueError('root_metadata_string_size_or_pointer_invalid')
    raw = b''.join(graph.io.read(pointer + start, min(4096, count - start),
                                node, pointer, count) for start in range(0, count, 4096))
    # The enclosing probe rechecks every read and current root before native end.
    if graph.io.read(node, 40, slot, node, 40) != header:
        raise ValueError('root_metadata_string_header_changed')
    return {**result, 'state': 'stored_string_pending_native_end',
            'value': raw.decode('utf-8', 'strict'), 'byte_count': count}


def read_current_root_metadata(io, candidates, *, path=(), text=False, string_field=None, children_text=False):
    session, packet_id, phase = io.session, io.session.packet_id, io.phase
    if type(packet_id) is not int or packet_id <= 0:
        raise ValueError('root_metadata_open_packet_required')
    result = {'kind': 'current_registered_root_metadata_research', 'native_packet_id': packet_id,
              'state': 'root_absent' if not candidates else 'root_not_unique', 'path': list(path),
              'nodes': [], 'methods': None, 'text': None, 'product_eligible': False,
              'global_input_owner_verified': False, 'object_lifetime': 'unproven'}
    if len(candidates) != 1:
        return result
    candidate = candidates[0]
    io.phase = 'current_registered_root_metadata'
    try:
        graph = ControlOptionsPacket(io, session.module_base)
        chain = candidate['chain']
        item = graph.from_display(number(chain['root']), number(chain['root_owner_slot']),
                                  expected=candidate['root'], wanted_class=candidate['root_class'])
        root_item = item
        root_display = item['display']
        result['nodes'].append({'via': 'registered_root', **graph.inspect(item)})
        if type(children_text) is not bool or (children_text and
                (tuple(path) != ('tfContainer',) or text or string_field is not None)):
            raise ValueError('root_metadata_children_text_options_invalid')
        for index, name in enumerate(path):
            parent = item
            text_leaf = text and index == len(path)-1
            item = graph.reference(parent, name, text=text_leaf)
            graph.ascend(item['display'], root_display)
            if text_leaf:
                result['text'] = {'via': name, **graph.describe(item), 'text': None,
                                  'text_state': 'pending_late_text'}
                io.pending_late_texts.append((graph, item, result['text'], 'text'))
            elif children_text and index == len(path) - 1:
                from native.current_credits_display_text import collect_credits_display_text
                result['display_text_research'] = collect_credits_display_text(graph, root_item, item)
            else:
                result['nodes'].append({'via': name, **graph.inspect(item)})
        if string_field is not None:
            result['stored_string'] = _owned_string(graph, item, string_field)
        elif not text and not children_text:
            result['methods'] = read_current_object_methods(io.read, build_id=BUILD_ID,
                module_base=session.module_base, item=item, expected_class=graph.class_name(item),
                method_container_count=2, max_reads=1800, max_seconds=3)
        if io.session is not session or session.packet_id != packet_id or type(session.packet_id) is not int:
            raise ValueError('root_metadata_packet_changed')
        result['state'] = 'current_root_metadata_pending_native_end'
        return result
    finally:
        io.phase = phase
