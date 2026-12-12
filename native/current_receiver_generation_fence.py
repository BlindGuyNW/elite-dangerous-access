"""Private typed InputManager queue-generation transition for plain fences."""

import hashlib
import struct

from native.as3_catalog import BUILD_ID, qualified_class_name
from native.current_menu_probe import number as _number
from native.current_text_fence import current_text_exact_ranges
from native.module_watch import ModuleWatchReads
from native.ui_input_bound_receiver import (
    CUSTOM_TRAITS_VTABLE, EVENT_DISPATCHER_TRAITS_VTABLE, EVENT_DISPATCHER_VTABLE,
)
from native.ui_input_callback_registry import read_input_callback_registry


# Bounded original-build factory, lifetime-field access and queue paths.
_MODULE_HASHES = (
    (0x458bf0, 69, 'bafa924b3e562c77ccbdd6b9e29a1f8d57a8f75b3cea05484bb22fdf7da6608e'),
    (0x37beb0, 43, '3ac0acdca7e7b6cf8e4fe81802eba19e806a6a2dc89e37cb2c8057122a276e80'),
    (0x3e2780, 33, 'e24d9ad386a880c1f00989db2d54124fb0a473e21799cc304bf1c4a9acd9a6c4'),
    (0x37c060, 110, '4d4d06ad886a6589c715a57b76249e82aeeda472aa3b806fc9f31ac6307c647c'),
    (0x46f091, 37, 'f8184cd3fcd853b5b789da9c7aa573720e091921880e424fd67fcf6de41dd181'),
    (0x35440e, 46, '1343e3b7f6d8458791f92520f8edd4e717cc875d8e202a9c3c53a1f4589a726e'),
    (0x3d2f30, 423, '6b1c0a3b36abb225c77ee9ec685163ce6518eaf14797640d53c5f145c41be3d4'),
    (0x3d3290, 300, 'e2db2917c41c3df5a21c83e7e65c228de2205efbc14fac77fbef5223294608b4'),
    (0x3d7310, 154, '8b6f8771d36ffae3b4211bc00e74c3ec1448f0bf839fd305a46d74fc4e70f1c4'),
    (0x3d42b0, 113, '72d8babfe6cae45a397fe57c6fb39ec33fd4f7e985e015e386de7482dfbff15c'),
    (0x3d7600, 102, '74ad92720c32e797c58f5f5ac49b676311039bf03e66b9be8a5d578feedf4a1d'),
    (0x3b5ab9, 77, 'f172b92188834b6255a816dd3a13a60177720c4299d7f8cc29010ed803ba4557'),
)
_FACTORY_SLOTS = ((CUSTOM_TRAITS_VTABLE+0x58, 0x37beb0),
                  (EVENT_DISPATCHER_TRAITS_VTABLE+0x58, 0x458bf0))
LATE_READS = 2
PREFIX_SIZE = 40
GENERATION_OFFSET = 24
QWORD = struct.Struct('<Q')


def _owned(io, key):
    raw = io.saved.get(key)
    if type(raw) is not bytes or len(raw) != key[1]:
        raise ValueError('receiver_generation_exact_owned_source_missing')
    return raw


def _q(raw, offset=0):
    return QWORD.unpack_from(raw, offset)[0]


def _generation(raw):
    if type(raw) is not bytes or len(raw) != PREFIX_SIZE:
        return None
    reference_count, = struct.unpack_from('<I', raw)
    word = _q(raw, GENERATION_OFFSET)
    if not 0 < reference_count < (1 << 22) or not 0x10000 <= word & ~3 < 1 << 47:
        return None
    return word & 3


def transition(expected, current):
    """Compare a full prefix with at most one of the supported increments."""
    old, new = _generation(expected), _generation(current)
    if old not in (0, 1) or new not in (old, old+1):
        return False
    return (expected[:GENERATION_OFFSET] == current[:GENERATION_OFFSET] and
            (_q(expected, GENERATION_OFFSET) & ~3) == (_q(current, GENERATION_OFFSET) & ~3) and
            expected[GENERATION_OFFSET+8:] == current[GENERATION_OFFSET+8:])


def _receiver_keys(io, candidate, packet):
    base = io.session.module_base
    detail = candidate['details']
    scope = detail['menu_state']
    if candidate['root_class'] != 'MainMenuApp' or scope != 'supported_home':
        return ()
    route, gate = detail['input_route'], detail['input_route_gate']
    chain = candidate['chain']
    if (route['chain'] != chain or type(packet) is not int or packet <= 0 or
            type(gate['native_packet_id']) is not int or gate['native_packet_id'] != packet or
            gate['current_conditional_route_qualified'] is not True or
            gate['all_helper_callback_dependencies_rechecked'] is not True):
        return ()
    resource, slot = map(_number, (chain['resource'], chain['resource_owner_slot']))
    saved_registry = route['callback_registry']
    current_registry = read_input_callback_registry(lambda *key: _owned(io, key),
        build_id=BUILD_ID, module_base=base, resource=resource, owner_slot=slot)
    registry_fields = ('resource', 'resource_owner_slot', 'registry', 'ready_for_invokes')
    if (any(current_registry[k] != saved_registry[k] for k in registry_fields) or
            any(current_registry[k] != gate['registry'][k] for k in registry_fields) or
            any(current_registry[k] != gate[k] for k in registry_fields[:2])):
        return ()
    keys, prefixes, identities = [], [], []
    for label, method in (('OnInputButton','onInputButton'), ('ReceivingButtons','onReceivingButtons')):
        old, = saved_registry['methods'][label]['callbacks']
        current, = current_registry['methods'][label]['callbacks']
        if (saved_registry['methods'][label]['method_handle'] != current_registry['methods'][label]['method_handle'] or
                any(old[key] != value for key,value in current.items())):
            return ()
        target = old['target']
        dispatch = target['method']
        node, raw = _number(current['node']), bytes.fromhex(current['node_raw_hex'])
        payload, method_index = struct.unpack_from('<QQ', raw, 0x30)
        if (target['kind'] != 'registered_bound_callback_metadata' or target['build_id'] != BUILD_ID or
                target['registered_receiver_metadata_verified'] is not True or
                struct.unpack_from('<I', raw, 0x28)[0] != 0x4b or payload & 7 != 2 or
                not 0 <= method_index < 2048 or dispatch['name'] != method or
                type(dispatch['index']) is not int or dispatch['index'] != method_index):
            return ()
        receiver = payload & ~2
        key = (receiver+8, PREFIX_SIZE, node+0x30, payload, 0x40)
        prefix = _owned(io, key)
        traits = _q(prefix, 0x20)
        if (tuple(_number(target[k]) for k in ('receiver','tagged_payload','payload_owner_slot','traits',
                  'object_vtable_rva')) != (receiver, payload, key[2], traits, EVENT_DISPATCHER_VTABLE) or
                bytes.fromhex(target['receiver_prefix_after_vptr_hex']) != prefix or _generation(prefix) not in (0,1)):
            return ()
        if label == 'OnInputButton':
            gate_receiver = gate['current_receiver']
            gate_cb = gate['callback']
            if (any(gate_cb[k] != current[k] for k in ('node','owner_slot','node_raw_hex','value_address')) or
                    any(gate_receiver[k] != target[k] for k in ('receiver','tagged_payload','payload_owner_slot',
                        'traits','object_vtable_rva','receiver_prefix_after_vptr_hex'))):
                return ()
        method_table = _q(_owned(io, (traits+0xb8,8,receiver+0x28,traits,0xf0)))
        backlink, values, count = struct.unpack('<QQQ', _owned(io,(method_table,24,traits+0xb8,method_table,24)))
        address = values+32*method_index
        if (backlink != traits or not method_index < count <= 2048 or _number(dispatch['value_address']) != address or
                _owned(io,(address,32,method_table+8,values,count*32)) != bytes.fromhex(dispatch['value_hex'])):
            return ()
        parent = _q(_owned(io, (traits+0xb0,8,receiver+0x28,traits,0xf0)))
        parent_raw = _owned(io, (parent,0x40,traits+0xb0,parent,0x40))
        proof = target['native_base_proof']
        if (proof['kind'] != 'current_native_parent' or _number(proof['parent']) != parent or
                _number(proof['owner_slot']) != traits+0xb0 or bytes.fromhex(proof['prefix_hex']) != parent_raw or
                proof['native_base_class'] != 'flash.events::EventDispatcher' or
                _number(proof['factory_rva']) != 0x458bf0 or _number(proof['custom_factory_delegate_rva']) != 0x37beb0 or
                _q(parent_raw) != base+EVENT_DISPATCHER_TRAITS_VTABLE or
                _q(_owned(io, (traits,8,receiver+0x28,traits,0xf0))) != base+CUSTOM_TRAITS_VTABLE):
            return ()
        fields = ((0,8),(0x28,8))
        if io.objects.get((receiver,EVENT_DISPATCHER_VTABLE,fields)) != {
                (0,8):QWORD.pack(base+EVENT_DISPATCHER_VTABLE),(0x28,8):QWORD.pack(traits)}:
            return ()
        qname = qualified_class_name(lambda *key: _owned(io, key), build_id=BUILD_ID,
            module_base=base, traits=traits, traits_owner_slot=receiver+0x28)
        if qname != target['class'] or qname['qualified_name'] != 'core.input::InputManager':
            return ()
        keys.append(key)
        prefixes.append(prefix)
        identities.append((receiver, traits, parent))
    if len(set(keys)) != 2 or prefixes[0] != prefixes[1] or identities[0] != identities[1]:
        return ()
    return tuple(keys)


def _candidate_keys(io, candidate, packet):
    try:
        return _receiver_keys(io, candidate, packet)
    except (KeyError, IndexError, TypeError, ValueError, OverflowError, struct.error):
        return ()


def enroll_receiver_generation(io, candidate):
    """Add exact original-build module proof to an existing opted-in cold packet."""
    if type(io) is not ModuleWatchReads or io.session.build_id != BUILD_ID:
        return False
    packet = io.session.packet_id
    if not _candidate_keys(io, candidate, packet):
        return False
    prior = io.phase
    try:
        io.phase = 'receiver_generation_module_proof'
        for rva, size, expected in _MODULE_HASHES:
            if hashlib.sha256(io.module_read(rva, size)).hexdigest() != expected:
                return False
        for rva, target in _FACTORY_SLOTS:
            if _q(io.module_read(rva, 8)) != io.session.module_base+target:
                return False
        return True
    finally:
        io.phase = prior


def _compiled_role(io, result, requests, excluded, counters):
    start, end = result['packet_start'], result['packet_end']
    packet = io.module_packet_id
    if (type(packet) is not int or packet <= 0 or io.session.packet_id is not None or
            any(type(row.get('packet_id')) is not int or row['packet_id'] != packet for row in (start,end)) or
            start.get('mapping_validation') != 'packet_observed_pages_ranges_end_pending_v3' or
            start.get('pending') is not True or start.get('validated') is not False or
            end.get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3' or
            end.get('anchor_validation') != 'per_request_and_end' or end.get('identity_and_file_verified_at_end') is not True or
            end.get('pending') is not False or end.get('validated') is not True or
            type(end.get('commands')) is not int or end['commands'] != io.count):
        return ()
    candidate, = result['candidates']
    keys = _candidate_keys(io, candidate, packet)
    if not keys or any(key in excluded or key in counters for key in keys):
        return ()
    address = keys[0][0]+GENERATION_OFFSET

    def intersects(start,size):
        return start < address+8 and address < start+size

    if (any((intersects(key[0],key[1]) and key not in keys) or intersects(key[2],8) for key in io.saved) or
            any(intersects(a,b-a) for a,b in current_text_exact_ranges(io))):
        return ()
    heap = {}
    modules = {}
    base = io.session.module_base
    for kind, args, raw, _ in requests:
        if kind == 'read':
            if intersects(args[2],8) or intersects(args[0],args[1]) and args not in keys:
                return ()
            if args in keys:
                heap[args] = raw
        elif kind == 'object':
            if intersects(args[0],8) or any(intersects(args[0]+off,n) for off,n in args[2]):
                return ()
        elif kind == 'module':
            if intersects(base+args[0],args[1]):
                return ()
            modules.update((args[0]+i,byte) for i,byte in enumerate(raw))
    if any(heap.get(key) != _owned(io,key) for key in keys):
        return ()
    for rva, size, expected in _MODULE_HASHES:
        raw = io.modules.get((rva,size))
        if (type(raw) is not bytes or len(raw) != size or hashlib.sha256(raw).hexdigest() != expected or
                any(modules.get(rva+i) != byte for i,byte in enumerate(raw))):
            return ()
    for rva,target in _FACTORY_SLOTS:
        raw = QWORD.pack(base+target)
        if io.modules.get((rva,8)) != raw or any(modules.get(rva+i) != byte for i,byte in enumerate(raw)):
            return ()
    return keys


def compile_receiver_generation(io, result, requests, *, excluded, counters):
    if type(io) is not ModuleWatchReads or io.session.build_id != BUILD_ID:
        return ()
    try:
        return _compiled_role(io,result,requests,excluded,counters)
    except (KeyError,IndexError,TypeError,ValueError,OverflowError,struct.error):
        return ()
