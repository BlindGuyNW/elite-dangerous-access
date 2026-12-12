"""Retain the qualified Home input receiver under its original native owners.

The cold resolver supplies the reviewed method and QName interpretation. Each
fresh sample rechecks its route anchors. The caller owns root uniqueness,
selection, native packet end, and publication. This does not observe delivery.
"""
from dataclasses import dataclass
from hashlib import sha256
import struct

from native.as3_event_listener import CUSTOM_TRAITS, INSTANCE, PARENT_TRAITS
from native.current_menu_probe import identity_key, number
from native.current_root_name_counter_fence import _same_cold_candidate
from native.current_read_fence import CurrentReadFence
from native.input_route_gate import (BUILD_ID, CODE_GATES, DISPATCH_DESCRIPTOR, DISPATCH_NAME, DISPATCH_SLOT,
                                     DISPATCH_TARGET, DISPATCH_THUNK, DISPATCH_TYPE)
from native.ui_input_callback_registry import read_input_callback_registry


_CALLBACK_REGISTRY_SIZE = 0x98
_CURRENT_CALLBACK_HANDLE = (0x78, 0x7a)


def _require(condition, reason):
    if not condition:
        raise ValueError('current_home_route_' + reason)


def _field_key(field, size):
    return (number(field['address']), size, number(field['owner_slot']), number(field['owner']), field['span'])


@dataclass(frozen=True, eq=False)
class HomeRoute:
    session: object
    baseline_packet_id: int
    module_base: int
    identity: tuple
    heap: tuple
    objects: tuple
    modules: tuple

    def check(self, io, *, guard=lambda: None):
        """Sample within a fresh packet. A caller may sample again after text."""
        session = io.session
        packet = session.packet_id

        def current():
            guard()
            _require(session is self.session and type(packet) is int and packet > self.baseline_packet_id
                     and session.packet_id == packet and session.build_id == BUILD_ID
                     and session.module_base == self.module_base and not session.closed
                     and not session.connection_failed and io.phase != 'discovery', 'fresh_packet_required')

        current()
        _require(identity_key(session.game) == self.identity, 'identity_changed')
        expected = dict(self.heap)

        def check_heap(key):
            raw = io.read(*key)
            _require(type(raw) is bytes and raw == expected[key], 'heap_changed')

        ordered_heap = tuple(sorted(expected, key=lambda key: (min(key[0], key[2]), key[0])))
        batch = getattr(io, 'batch_heap_recheck', None)
        if callable(batch):
            batch(ordered_heap, check_heap, lambda: len(ordered_heap), current)
        else:
            for key in ordered_heap:
                current()
                check_heap(key)
        for key, fields in self.objects:
            current()
            value = io.object_fields(*key)
            _require(type(value) is dict and value == dict(fields), 'receiver_type_changed')
        module_expected = dict(sorted(self.modules, key=lambda item: item[0][0]))
        batch_module = getattr(io, 'batch_module_recheck', None)
        if callable(batch_module) and len(module_expected) >= 2:
            def check_module(key):
                value = io.module_read(*key)
                _require(type(value) is bytes and value == module_expected[key], 'dispatch_image_or_slot_changed')

            batch_module(tuple(module_expected), check_module, lambda: len(module_expected), current)
        else:
            for key, raw in module_expected.items():
                current()
                value = io.module_read(*key)
                _require(type(value) is bytes and value == raw, 'dispatch_image_or_slot_changed')
        current()


class _ColdRoute:
    def __init__(self, io, *, compact_body=False):
        self.io = io
        self.compact_body = compact_body
        self.heap = {}
        self.objects = {}
        self.modules = {}

    def read(self, *key):
        value = self.io.saved[key]
        _require(type(value) is bytes and len(value) == key[1], 'cold_read_invalid')
        self.heap[key] = value
        return value

    def word(self, *key):
        return struct.unpack('<Q', self.read(*key))[0]

    def field(self, field, size):
        key = _field_key(field, size)
        raw = self.read(*key)
        _require(raw == bytes.fromhex(field['raw_hex']), 'cold_field_disagrees')
        return raw

    def module(self, rva, size):
        raw = self.io.modules[rva, size]
        _require(type(raw) is bytes and len(raw) == size, 'cold_module_invalid')
        self.modules[rva, size] = raw
        return raw

    def retain_callback_registry(self, registry):
        address, slot = (number(registry[name]) for name in ('registry', 'registry_owner_slot'))
        width = _CALLBACK_REGISTRY_SIZE
        key = (address, width, slot, address, width)
        source = self.heap[key]
        _require(slot == number(registry['resource']) + 0x600
                 and source.hex() == registry['registry_header_hex'], 'cold_registry_header_disagrees')
        start, stop = _CURRENT_CALLBACK_HANDLE
        # The native invoker puts the current uint16 callback handle at +0x78
        # until it returns. Resolve the registry from the full cold sample,
        # then recheck the two stable ranges through the original owner.
        pieces = ((0, start), (stop, width))
        retained = {}
        for request, raw in self.heap.items():
            if request != key:
                retained[request] = raw
                continue
            for low, high in pieces:
                part = (address + low, high - low, slot, address, width)
                expected = raw[low:high]
                _require(self.heap.get(part, expected) == expected, 'cold_registry_header_alias_disagrees')
                retained[part] = expected
        self.heap = retained

    def declaration(self, catalog, binding):
        instance, traits = number(catalog['instance']), number(catalog['traits'])
        address = number(binding['row_address'])
        container, slot, owner, span = traits + 0x28, instance + 0x28, traits, 0x48
        for group in catalog['containers']:
            _require(number(group['address']) == container, 'cold_declaration_container_disagrees')
            base, parent, array, count = struct.unpack('<4Q', self.read(container, 32, slot, owner, span))
            _require((base, parent, array, count) == (group['base_index'], number(group['parent_container']),
                     number(group['slot_array']), group['own_count']), 'cold_declaration_header_disagrees')
            index = binding['relative_index']
            if 0 <= index < count and address == array + 64 * index:
                offset = 4096 * (index // 64)
                length = min(4096, count * 64 - offset)
                raw = self.read(array + offset, length, container + 16, array, count * 64)
                start = index * 64 - offset
                _require(raw[start:start + 64] == bytes.fromhex(binding['raw_hex']),
                         'cold_declaration_disagrees')
                return
            container, slot, owner, span = parent, container + 8, parent, 32
        raise ValueError('current_home_route_cold_declaration_missing')

    def method(self, traits, instance, method):
        table = self.word(traits + 0xb8, 8, instance + 0x28, traits, 0xf0)
        backlink, values, count = struct.unpack('<3Q', self.read(table, 24, traits + 0xb8, table, 24))
        address = number(method['value_address'])
        _require(backlink == traits and 0 < count <= 2048 and values <= address < values + count * 32
                 and (address - values) % 32 == 0, 'cold_method_table_disagrees')
        raw = self.read(address, 32, table + 8, values, count * 32)
        _require(raw == bytes.fromhex(method['value_hex']), 'cold_method_value_disagrees')

    def declaring_file(self, method):
        address = number(method['value_address'])
        declaring = number(method['declaring_traits'])
        cls = self.word(declaring + 0xe8, 8, address + 24, declaring, 0xf0)
        traits = self.word(cls + 0x28, 8, declaring + 0xe8, cls, 0x30)
        file = self.word(traits + 0x100, 8, cls + 0x28, traits, 0x108)
        if 'abc_file' in method:
            _require(file == number(method['abc_file']), 'cold_method_file_disagrees')

    def original_body(self, method):
        """Keep the reviewed CFG and exception table tied to its live ABC owner."""
        original, source = method['original_body'], method['original_abc']
        file, file_slot, abc = (number(method['abc_file']), number(method['abc_file_owner_slot']),
                                number(source['abc']))
        _require(self.word(file + 0xa0, 8, file_slot, file, 0x148) == abc, 'cold_original_abc_disagrees')
        mapping, count = struct.unpack('<2Q', self.read(abc + 0xa8, 16, file + 0xa0, abc, 0x188))
        method_id, index = method['method_id'], original['body_index']
        _require(0 <= method_id < count <= 8192, 'cold_original_body_map_invalid')
        raw = self.read(mapping + 4 * method_id, 4, abc + 0xa8, mapping, 4 * count)
        _require(int.from_bytes(raw, 'little') == index, 'cold_original_body_index_disagrees')
        table, count, capacity = struct.unpack('<3Q', self.read(abc + 0x90, 24, file + 0xa0, abc, 0x188))
        _require((table, count, capacity) == (number(original['body_table']), original['body_count'],
                 original['body_capacity']) and 0 <= index < count <= capacity, 'cold_original_body_table_disagrees')
        slot, address = number(original['body_owner_slot']), number(original['original_body'])
        _require(slot == table + 8 * index and self.word(slot, 8, abc + 0x90, table, count * 8) == address,
                 'cold_original_body_owner_disagrees')
        # The cold decoder read variable-length header/tail values one byte at
        # a time. Enroll precisely those requests and the full instruction span.
        offset, end = original['code_offset'], original['serialized_size']
        code = bytes.fromhex(original['code_hex'])
        code_end = offset + len(code)
        _require(0 < offset < code_end < end <= 4096 and number(original['code']) == address + offset
                 and self.read(address + offset, len(code), slot, address, code_end) == code,
                 'cold_original_body_code_disagrees')
        header = tuple((address + pos, 1, slot, address, pos + 1) for pos in range(offset))
        tail = tuple((address + pos, 1, slot, address, pos + 1) for pos in range(code_end, end))
        if not self.compact_body:
            for key in (*header, *tail):
                self.read(*key)
            return
        # The completed cold packet covered the entire serialized body.
        # Retain those same bytes under the same owner in one live request.
        instruction = address + offset, len(code), slot, address, code_end
        fragments = (*header, instruction, *tail)
        body = b''.join(self.read(*key) for key in fragments)
        for key in fragments:
            del self.heap[key]
        merged = address, end, slot, address, end
        _require(self.heap.setdefault(merged, body) == body, 'cold_original_body_alias_conflict')

    def receiver(self, registered, callback):
        target = registered['target']
        identity = tuple(number(target[k]) for k in ('receiver', 'payload_owner_slot', 'tagged_payload', 'traits'))
        instance, slot, tag, traits = identity
        _require(target['registered_receiver_metadata_verified'] is True
                 and target['class']['qualified_name'] == 'core.input::InputManager'
                 and number(target['object_vtable_rva']) == INSTANCE
                 and number(callback['payload_raw']) == tag == instance + 2
                 and slot == number(callback['value_address']) + 0x20, 'cold_receiver_disagrees')
        fields = ((0, 8), (0x28, 8))
        object_key = instance, INSTANCE, fields
        snapshot = {fields[0]: struct.pack('<Q', self.io.session.module_base + INSTANCE),
                    fields[1]: struct.pack('<Q', traits)}
        _require(self.io.objects[object_key] == snapshot
                 and self.word(instance + 0x28, 8, slot, tag, 0x40) == traits, 'cold_receiver_type_disagrees')
        self.objects[object_key] = tuple(snapshot.items())
        native = target['native_base_proof']
        parent = number(native['parent'])
        base = self.io.session.module_base
        _require(native['native_base_class'] == 'flash.events::EventDispatcher'
                 and self.word(traits, 8, instance + 0x28, traits, 0xf0) == base + CUSTOM_TRAITS
                 and self.word(traits + 0xb0, 8, instance + 0x28, traits, 0xf0) == parent,
                 'cold_receiver_native_base_disagrees')
        _require(self.word(parent, 8, traits + 0xb0, parent, 8) == base + PARENT_TRAITS,
                 'cold_receiver_parent_disagrees')
        method = target['method']
        _require(method['index'] == number(callback['aux_raw']), 'cold_callback_method_disagrees')
        self.method(traits, instance, method)
        self.declaring_file(method)
        for binding in method['bindings']:
            self.declaration(target['catalog'], binding)
        return identity


def _compile(cold, candidate, packet, *, scope_name):
    details, chain = candidate['details'], candidate['chain']
    route, gate, scope = (details[name] for name in ('input_route', 'input_route_gate', 'focus_input_scope'))
    _require(candidate['root_class'] == 'MainMenuApp' and candidate['target_mask_and_gate_pass'] is True
             and scope_name in ('supported_home', 'supported_help', 'supported_options')
             and details['menu_state'] == scope_name and details['named_and_content_focus_agree'] is True
             and route['chain'] == chain and gate['native_packet_id'] == packet
             and gate['current_conditional_route_qualified'] is True and gate['unqualified_reasons'] == []
             and gate['all_helper_callback_dependencies_rechecked'] is True
             and gate['same_current_focus_manager_and_bubble_verified'] is True
             and gate['default_prevention_branch_verified'] is True
             and gate['current_self_listener_and_delegate_absent'] is True, 'cold_gate_unqualified')
    registry = read_input_callback_registry(cold.read, build_id=BUILD_ID, module_base=cold.io.session.module_base,
        resource=number(chain['resource']), owner_slot=number(chain['resource_owner_slot']))
    prior = route['callback_registry']
    registry_fields = ('resource', 'resource_owner_slot', 'registry', 'ready_for_invokes')
    _require(all(registry[k] == prior[k] == gate['registry'][k] for k in registry_fields), 'cold_registry_disagrees')
    cold.retain_callback_registry(registry)
    receivers = []
    for external, internal in (('OnInputButton', 'onInputButton'), ('ReceivingButtons', 'onReceivingButtons')):
        callback, = registry['methods'][external]['callbacks']
        registered, = prior['methods'][external]['callbacks']
        _require(callback == {k: v for k, v in registered.items() if k != 'target'}
                 and registered['target']['method']['name'] == internal, 'cold_callback_disagrees')
        receivers.append(cold.receiver(registered, callback))
    primary, secondary = receivers
    instance, slot, tag, traits = primary
    target = gate['current_receiver']
    _require((instance, tag, traits) == (secondary[0], secondary[2], secondary[3])
             and primary == tuple(number(target[k]) for k in ('receiver', 'payload_owner_slot', 'tagged_payload', 'traits'))
             and gate['callback'] == registry['methods']['OnInputButton']['callbacks'][0], 'cold_gate_receiver_disagrees')
    cold.original_body(target['method'])

    listener = gate['event_listener_storage']
    prefix = cold.read(instance + 0x28, 0x58, slot, tag, 0x7e)
    _require(prefix == bytes.fromhex(listener['prefix_hex']) and not any(prefix[0x20:0x28])
             and not any(prefix[0x30:0x38]), 'cold_listener_or_delegate_present')
    enabled = gate['enabled']
    cold.declaration(target['catalog'], enabled['binding'])
    offset = enabled['binding']['offset_or_index']
    _require(enabled['value'] is True and number(enabled['address']) == instance + offset
             and cold.read(instance + offset, 1, slot, tag, 4094) == b'\1', 'cold_receiver_disabled')

    dispatch = gate['native_dispatch']
    cold.declaration(target['catalog'], dispatch['binding'])
    cold.method(traits, instance, dispatch)
    strategy = cold.read(traits + 0x88, 12, instance + 0x28, traits, 0x94)
    native_type = int.from_bytes(strategy[8:], 'little')
    display_route = ((native_type - 0x18) & 0xffffffff) <= 0xc and not strategy[0] & 0x20
    _require(strategy == bytes.fromhex(dispatch['traits_gate_hex'])
             and dispatch['native_non_display_self_route_selected'] is True and not display_route,
             'cold_dispatch_strategy_disagrees')
    base = cold.io.session.module_base
    dispatch_slot = struct.pack('<QiI', base + DISPATCH_TARGET, 0, 0)
    descriptor = struct.pack('<6Q', base + DISPATCH_THUNK, base + DISPATCH_TYPE, base + DISPATCH_NAME, 0, 0x240, 0)
    _require(cold.module(DISPATCH_SLOT, 16) == bytes.fromhex(dispatch['slot_hex']) == dispatch_slot
             and cold.module(DISPATCH_DESCRIPTOR, 48) == bytes.fromhex(dispatch['descriptor_hex']) == descriptor
             and cold.module(DISPATCH_NAME, 14) == b'dispatchEvent\0'
             and all(sha256(cold.module(rva, size)).hexdigest() == digest for rva, size, digest in CODE_GATES),
             'cold_dispatch_code_disagrees')

    static = gate['focus_manager']
    manager, prior_manager = static['current_instance'], scope['fresh_static_source']['current_instance']
    address, owner_slot, traits = (number(manager[k]) for k in ('address', 'owner_slot', 'instance_traits'))
    _require(static['state'] == 'current_named_static_instance_reference'
             and manager['class_name']['qualified_name'] == 'core.focus::FocusManager'
             and all(manager[k] == prior_manager[k] for k in ('address', 'owner_slot', 'instance_traits')),
             'cold_manager_disagrees')
    singleton = static['instance_binding']['field']
    _require(number(singleton['address']) == owner_slot
             and int.from_bytes(cold.field(singleton, 8), 'little') == address, 'cold_singleton_disagrees')
    cold.declaration(static['static_catalog'], singleton['binding'])
    for key in ('vtable_read', 'instance_traits_pointer_read'):
        saved = manager[key]
        _require(cold.read(*saved['request']) == bytes.fromhex(saved['raw_hex']), 'cold_manager_type_disagrees')
    bubble = gate['current_bubble_method']
    prior_bubble = scope['current_methods']['bubbleInputThroughFocusChain']
    _require(all(bubble[k] == prior_bubble[k] for k in ('binding', 'value_address', 'value_hex')),
             'cold_bubble_disagrees')
    cold.method(traits, address, bubble)
    cold.declaring_file(bubble)
    cold.original_body(bubble)
    cold.declaration(manager['catalog'], bubble['binding'])
    if scope_name in ('supported_help', 'supported_options'):
        getter = scope['current_methods']['getFocus']
        named_getter = details['named_focus']['methods']['getFocus']
        _require(all(getter[k] == named_getter[k] for k in ('value_address', 'value_hex', 'original_body')),
                 'cold_getter_disagrees')
        cold.method(traits, address, getter)
        cold.declaring_file(getter)
        cold.original_body(getter)
        cold.declaration(manager['catalog'], getter['binding'])
    _require(scope['current_fields'] == gate['current_scope_fields'], 'cold_scope_disagrees')
    for name, field in scope['current_fields'].items():
        cold.declaration(manager['catalog'], field['binding'])
        if name in ('_focusLockedGlobally', '_focusLockedAbove'):
            size = 1 if name == '_focusLockedGlobally' else 8
            _require(cold.field(field, size) == bytes(size), 'cold_scope_locked')


def compile_home_route(io, report, fence, *, scope_name='supported_home'):
    """Return the addressed route proof from a completed, allowlisted capture."""
    try:
        candidate = _same_cold_candidate(io, report)
        session, packet = io.session, io.module_packet_id
        _require(candidate is not None and type(fence) is CurrentReadFence and fence.session is session
                 and not fence.retired and fence.baseline_packet_id == packet
                 and report['complete'] is True and report['build_id'] == session.build_id == BUILD_ID
                 and report['candidate_count'] == 1 and report['packet_end']['validated'] is True
                 and report['packet_end']['pending'] is False and session.packet_id is None
                 and not session.closed and not session.connection_failed
                 and fence.identity == identity_key(report['game']) == identity_key(session.game)
                 and fence.base == number(report['module_base']) == session.module_base, 'cold_packet_invalid')
        cold = _ColdRoute(io, compact_body=scope_name == 'supported_home')
        _compile(cold, candidate, packet, scope_name=scope_name)
        return HomeRoute(session, packet, session.module_base, fence.identity, tuple(cold.heap.items()),
                         tuple(cold.objects.items()), tuple(cold.modules.items()))
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError, struct.error):
        return None
