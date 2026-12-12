"""Enroll only proved diagnostic Home input-mode reads for cold fence omission."""

import struct

from native.as3_catalog import BUILD_ID, decode_slot_rows, qualified_class_name
from native.current_focus_runtime_dependencies import _cover, _owned, _source_aliases, _text, overlap, q
from native.current_menu_probe import number
from native.current_text_fence import current_text_exact_ranges
from native.ui_input_callback_registry import read_input_callback_registry


def require(condition):
    if not condition:
        raise ValueError('home_diagnostic_input_mode_source_unverified')


def _named_row(io, catalog, name, offset, namespace):
    (container, row), = ((group, row) for group in catalog['containers']
                         for row in group['slots'] if row.get('name') == name)
    address, raw = number(row['row_address']), bytes.fromhex(row['raw_hex'])
    count, array = container['own_count'], number(container['slot_array'])
    key = (array, count * 64, number(container['address']) + 16, array, count * 64)
    encoded = _owned(io, key)
    index = row['relative_index']
    require(0 <= index < count and address == array + index * 64
            and encoded[index * 64:(index + 1) * 64] == raw)
    decoded, = decode_slot_rows(raw, row['index'])
    require(decoded['storage_kind'] == 9 and decoded['offset_or_index'] == offset
            and row['storage_kind'] == 9 and row['offset_or_index'] == offset
            and number(decoded['namespace_pointer']) == number(row['namespace_pointer']) == namespace
            and number(decoded['name_node']) == number(row['name_node']))
    require(_text(io, number(row['name_node']), address)[4] == name)
    return row


def _inputs(io, candidate, packet):
    detail, chain = candidate['details'], candidate['chain']
    route, gate = detail['input_route'], detail['input_route_gate']
    require(candidate['root_class'] == 'MainMenuApp' and detail['menu_state'] == 'supported_home'
            and candidate['target_mask_and_gate_pass'] is True and detail['named_and_content_focus_agree'] is True
            and route['chain'] == chain and gate['native_packet_id'] == packet
            and gate['current_conditional_route_qualified'] is True
            and gate['all_helper_callback_dependencies_rechecked'] is True)
    resource, resource_slot = (number(chain[name]) for name in ('resource', 'resource_owner_slot'))
    registry = read_input_callback_registry(lambda *key: _owned(io, key),
        build_id=BUILD_ID, module_base=io.session.module_base, resource=resource, owner_slot=resource_slot)
    require(all(registry[key] == route['callback_registry'][key] == gate['registry'][key]
                for key in ('resource', 'resource_owner_slot', 'registry', 'ready_for_invokes')))
    namespace = gate['current_qnames']['_enabled']['namespace']
    require(namespace['kind_low4'] == 3 and namespace['uri']['text'] == '')
    receiver_roles, receiver_identities, receiver_values = [], [], []
    for external, internal in (('OnInputButton', 'onInputButton'), ('ReceivingButtons', 'onReceivingButtons')):
        callback, = registry['methods'][external]['callbacks']
        older, = route['callback_registry']['methods'][external]['callbacks']
        require(all(callback[k] == older[k] for k in callback))
        target, payload = older['target'], number(callback['payload_raw'])
        receiver, slot, tag, traits = (number(target[key]) for key in
            ('receiver', 'payload_owner_slot', 'tagged_payload', 'traits'))
        require(target['registered_receiver_metadata_verified'] is True
                and target['class']['qualified_name'] == 'core.input::InputManager'
                and target['method']['name'] == internal and target['method']['index'] == number(callback['aux_raw'])
                and tag == payload == receiver + 2 and slot == number(callback['value_address']) + 0x20
                and _cover(io, slot, 8) == struct.pack('<Q', tag)
                and _cover(io, number(target['method']['value_address']), 32) == bytes.fromhex(target['method']['value_hex'])
                and q(_owned(io, (receiver + 0x28, 8, slot, tag, 0x40))) == traits)
        if not receiver_roles:
            require(qualified_class_name(lambda *key: _owned(io, key), build_id=BUILD_ID,
                module_base=io.session.module_base, traits=traits, traits_owner_slot=receiver+0x28) == target['class'])
        if external == 'OnInputButton':
            require(all(gate['callback'][key] == callback[key] for key in ('node', 'owner_slot', 'node_raw_hex'))
                    and all(gate['current_receiver'][key] == target[key]
                            for key in ('receiver', 'traits', 'payload_owner_slot', 'tagged_payload')))
        catalog = target['catalog']
        require(number(catalog['instance']) == receiver and number(catalog['traits']) == traits)
        row = _named_row(io, catalog, '_mostRecentInputMethod', 0x88, number(namespace['address']))
        require(q(bytes.fromhex(row['raw_hex'])[40:48]) == number(target['method']['abc_file']))
        key = receiver + 0x88, 8, slot, tag, 4094
        value = row['value']
        require(value['state'] == 'candidate' and bytes.fromhex(value['raw_hex']) == _owned(io, key))
        receiver_roles.append(key)
        receiver_identities.append((receiver, traits, tag))
        receiver_values.append(value)
    require(len(set(receiver_roles)) == 2 and receiver_identities[0] == receiver_identities[1]
            and receiver_values[0] == receiver_values[1])

    scope = detail['focus_input_scope']
    expected_fields = {'_currentFocus', '_focusLockedGlobally', '_focusLockedAbove'}
    require(set(scope['current_fields']) == set(gate['current_scope_fields']) == expected_fields
            and scope['current_fields'] == gate['current_scope_fields'])
    manager, older = gate['focus_manager']['current_instance'], scope['fresh_static_source']['current_instance']
    require(manager['class_name']['qualified_name'] == 'core.focus::FocusManager'
            and all(manager[key] == older[key] for key in ('address', 'instance_traits', 'owner_slot')))
    named, = (x for x in manager['data_fields'] if x['name'] == '_inputFocusMode')
    old_named, = (x for x in older['data_fields'] if x['name'] == '_inputFocusMode')
    owner, owner_slot, traits = (number(manager[key]) for key in ('address', 'owner_slot', 'instance_traits'))
    require(named == old_named and named['storage_kind'] == 9 and number(named['owner']) == owner
            and number(named['owner_slot']) == owner_slot and number(named['address']) == owner + 0x98
            and named['span'] == 4096 and named['value_state'] == 'reference_not_followed')
    mode_binding = _named_row(io, manager['catalog'], '_inputFocusMode', 0x98,
                              number(scope['current_fields']['_currentFocus']['binding']['namespace_pointer']))
    require(mode_binding == named['binding'] and q(_owned(io, (owner + 0x28, 8, owner_slot, owner, 0x30))) == traits)
    mode_key = (owner + 0x98, 8, owner_slot, owner, 4096)
    require(bytes.fromhex(named['raw_hex']) == _owned(io, mode_key))

    diagnostic, = {q(_owned(io, key)) for key in receiver_roles}
    node, chars, _header, _data, value = _text(io, diagnostic, receiver_roles[0][0])
    require(value == receiver_values[0]['value'])
    return (*receiver_roles, mode_key, node, chars)


def compile_home_input_mode_omissions(io, report, *, text_refresh, local_key, focus_key):
    """Return the exact safe omission keys, or an empty set for the original fence."""
    try:
        session = io.session
        start, end = report['packet_start'], report['packet_end']
        packet = end['packet_id']
        candidate, = report['candidates']
        require(report['complete'] is True and report['build_id'] == session.build_id == BUILD_ID
                and report['candidate_count'] == 1 and session.packet_id is None and io.module_packet_id == packet
                and start['packet_id'] == packet and packet > 0 and end['validated'] is True
                and end['pending'] is False and end['identity_and_file_verified_at_end'] is True
                and end['commands'] == io.count == report['request_count']
                and text_refresh.baseline_packet_id == packet and local_key in io.saved and focus_key in io.saved)
        keys = _inputs(io, candidate, packet)
        require(len(set(keys)) == 5 and set(keys).isdisjoint(text_refresh.dynamic_keys))
        regions = _source_aliases(io, keys)
        for index, key in enumerate(keys):
            anchor = key[2], key[2] + 8
            overlaps = [region for region in regions if overlap(anchor, region)]
            # Only the cold string's own two owner steps are allowed in the
            # omitted closure. No retained read can depend on these anchors.
            expected = []
            if index >= 3:
                owner = keys[0] if index == 3 else keys[3]
                expected = [(owner[0], owner[0] + owner[1])]
            require(overlaps == expected)
        protected = list(current_text_exact_ranges(io))
        for address, size, slot, _, _ in (*text_refresh.dynamic_keys, local_key, focus_key):
            protected.extend(((address, address + size), (slot, slot + 8)))
        require(not any(overlap(protected_range, region) for protected_range in protected for region in regions))
        return frozenset(keys)
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError, struct.error):
        return frozenset()
