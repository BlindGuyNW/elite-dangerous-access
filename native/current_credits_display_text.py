"""Bounded research of current Credits display children; no product authority.

Caller owns one open current registered-root packet and performs outer recheck,
late text batch, root-chain/source/coordinator recheck and native end.
"""
from collections import deque
from native.current_menu_probe import VT, u64

MAX_NODES = 96
MAX_DEPTH = 4
MAX_CHILDREN = 64
MAX_TEXTS = 32


def collect_credits_display_text(graph, root, container):
    io = graph.io
    session = io.session
    packet = session.packet_id
    if type(packet) is not int or packet <= 0:
        raise ValueError('credits_display_open_packet_required')
    if graph.instances.get(root['as3']) != root or graph.class_name(root) != 'CreditsApp':
        raise ValueError('credits_display_current_root_unverified')
    # Caller just resolved the named field from this current root and checked ancestry.
    graph.ascend(container['display'], root['display'])
    node = graph.nodes[container['display']]
    if node['kind'] != 'container':
        raise ValueError('credits_display_container_unverified')
    result = {'state': 'pending_native_end', 'native_packet_id': packet,
              'root_class': 'CreditsApp', 'texts': [],
              'traversal_complete': True, 'stop_reason': None,
              'global_visibility_verified': False, 'scroll_clip_verified': False,
              'logical_order_verified': False, 'stored_string_equivalent': None,
              'product_eligible': False}
    queue = deque([(node, 0, bool(root['own_visible'] and node['own_visible']))])
    seen = {root['display'], container['display']}
    while queue and result['traversal_complete']:
        parent, depth, visible_path = queue.popleft()
        children = graph.children(parent, maximum=MAX_CHILDREN)
        for address, owner_slot in children:
            if address in seen or len(seen) >= MAX_NODES:
                raise ValueError('credits_display_cycle_or_node_limit')
            seen.add(address)
            child = graph.display(address, owner_slot)
            if child['parent'] != parent['address']:
                raise ValueError('credits_display_parent_mismatch')
            visible = visible_path and child['own_visible']
            if not visible:
                # graph.display just read this child through its actual array
                # slot and checked the parent backlink. Strict ascend rejects
                # hidden nodes; never follow or report their subtrees.
                continue
            graph.ascend(address, root['display'])
            if child['kind'] == 'container':
                if depth + 1 >= MAX_DEPTH:
                    raise ValueError('credits_display_depth_limit')
                queue.append((child, depth + 1, visible))
            elif child['kind'] == 'text':
                if len(result['texts']) >= MAX_TEXTS:
                    # Keep the owned prefix for late text and native-end checks.
                    result['traversal_complete'] = False
                    result['stop_reason'] = 'credits_display_text_limit'
                    break
                bridge_index = child['bridge_index']
                if not bridge_index:
                    raise ValueError('credits_display_text_bridge_missing')
                bridge_slot = address + bridge_index * 4
                bridge = io.read(bridge_slot, 32, owner_slot, address, 0x500)
                first, second = u64(bridge, 8), u64(bridge, 16)
                instance = second or first
                instance_slot = bridge_slot + (16 if second else 8)
                # Existing text=True verifies exact instance/display vptr and
                # both bridge directions; no built-in traits class assumption.
                text = graph.instance(instance, instance_slot, text=True, expected_display=address)
                if graph.nodes[address]['vtable_rva'] != VT['text']:
                    raise ValueError('credits_display_text_type_changed')
                entry = {'display': hex(address), 'own_and_ancestor_visible': visible,
                         'text': None, 'text_state': 'pending_late_text'}
                result['texts'].append(entry)
                io.pending_late_texts.append((graph, text, entry, 'text'))
            else:
                raise ValueError('credits_display_type_unverified')
    if io.session is not session or session.packet_id != packet or type(session.packet_id) is not int:
        raise ValueError('credits_display_packet_changed')
    return result
