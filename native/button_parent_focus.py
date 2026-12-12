"""Current Button interface getter/parent evidence, without calling the VM.

This is a conditional verifier, not a statement about every Button's body.
It scans all bounded current slot *rows*, but decodes only names whose current
ASString length can match the two exact names below. Only the selected interface
getter's current dispatch Value/declaring ancestor/file is followed. Kinds 12
and 14 use the same exact getter index in the verified current native read
consumer; the adjacent setter is not read. This avoids
enumerating unrelated methods (the actual full Button catalog exceeded the
generic method reader's 1,800-read budget).

The original getter must be the five-instruction ``this._parentFocusElement``
return. Its current file's interned-name and namespace cache must identify the
actual reference field row. A supported return remains pending outer current
Resource/root/focus binding, late text, uncached recheck, native end, coordinator
and output-freshness gates. The caller must separately connect its current
FocusManager's interface QName to this getter namespace. No complete VM property
resolution, input delivery, global/modal order or physical lifetime is claimed.
"""
from __future__ import annotations

import hashlib
import math
import struct
import time
from types import SimpleNamespace

from native.as3_catalog import BUILD_ID, decode_slot_rows, qualified_class_name
from native.control_options_probe import ControlOptionsPacket
from native.current_object_methods import _containers, _number, FILELESS_DISPATCH_EVIDENCE
from native.current_object_original_abc import read_current_object_original_abc
from native.dropdown_expansion import _qname
from native.focus_manager_domain import DomainReader, _ptr

BUTTON = 'core.components::Button'
GETTER = 'parentFocusElement'
FIELD = '_parentFocusElement'
INTERFACE = 'core.focus:IFocusElement'
SELECTOR = {'name': GETTER, 'namespace_kind_low4': 0,
            'namespace_uri': INTERFACE, 'storage_kind': 12}
IDENTITY = ('as3', 'owner_slot', 'traits', 'display')
OPS = ['getlocal0', 'pushscope', 'getlocal0', 'getproperty', 'returnvalue']


def _fail(reason):
    raise ValueError('button_parent_focus_' + reason)


def _identity(item):
    try:
        result = tuple(_number(item[key]) for key in IDENTITY)
        for value in result:
            _ptr(value, 'button_identity')
        return result
    except (KeyError, TypeError, ValueError):
        _fail('current_item_identity_invalid')


class _Reads:
    def __init__(self, read, maximum, seconds):
        if (not callable(read) or type(maximum) is not int or not 1 <= maximum <= 6000 or
                type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 < seconds <= 3):
            _fail('budget_invalid')
        self.reader, self.maximum, self.seconds = read, maximum, seconds
        self.started, self.count = time.monotonic(), 0
        self.dependencies, self.bytes = {}, {}

    def deadline(self):
        elapsed = time.monotonic() - self.started
        if elapsed < 0 or elapsed >= self.seconds:
            _fail('deadline')

    def read(self, address, size, slot, owner, span):
        self.deadline()
        _ptr(address, 'address', 1); _ptr(slot, 'owner_slot'); _ptr(owner, 'owner', 1)
        if (type(size) is not int or not 1 <= size <= 4096 or type(span) is not int or
                not 1 <= span <= 1048576 or not owner <= address < address + size <= owner + span < 1 << 47):
            _fail('read_bounds')
        if self.count >= self.maximum:
            _fail('read_limit')
        self.count += 1
        raw = self.reader(address, size, slot, owner, span)
        self.deadline()
        if type(raw) is not bytes or len(raw) != size:
            _fail('short_read')
        for index, byte in enumerate(raw):
            if self.bytes.setdefault(address + index, byte) != byte:
                _fail('dependency_changed')
        self.dependencies.setdefault((address, size, slot, owner, span), raw)
        return raw

    def finish(self):
        for args, prior in reversed(list(self.dependencies.items())):
            if self.read(*args) != prior:
                _fail('dependency_changed')
        self.deadline()


def _named_rows(view, item):
    """Complete row ancestry; exact two names only, no inferred method IDs."""
    chain = _containers(view, item['traits'], item['as3'])
    groups, named = [], []
    lengths = {len(GETTER.encode()), len(FIELD.encode())}
    for c in chain:
        count, rows, container = c['count'], c['rows'], c['address']
        raw = b''.join(view.read(rows + off, min(4096, count * 64 - off),
            container + 16, rows, count * 64) for off in range(0, count * 64, 4096))
        retained = []
        for row in decode_slot_rows(raw, c['base_index']):
            address = rows + row['relative_index'] * 64
            node = row['name_node']
            if not node:
                continue
            _ptr(node, 'slot_name_node')
            length, = struct.unpack('<I', view.read(node + 32, 4, address, node, 40))
            if length > 256:
                _fail('slot_name_length_unsupported')
            if length not in lengths:
                continue
            name = view.string(node, address)['text']
            if name not in (GETTER, FIELD):
                continue
            row.update(row_address=hex(address), name=name, name_node=hex(node),
                       namespace_pointer=hex(row['namespace_pointer']))
            retained.append(row)
            named.append((container, row))
        groups.append({'address': hex(container), 'base_index': c['base_index'],
            'parent_container': hex(c['parent']), 'slot_array': hex(rows),
            'own_count': count, 'retained_count': len(retained),
            'raw_rows_sha256': hashlib.sha256(raw).hexdigest(), 'slots': retained})
    return chain, groups, named


def _metadata(view, current, description):
    chain, groups, rows = _named_rows(view, current)
    methods = []
    for container, row in rows:
        if row['name'] != GETTER:
            continue
        namespace = view.namespace(_number(row['namespace_pointer']), _number(row['row_address']) + 24)
        if namespace['kind_low4'] == 0 and namespace['uri']['text'] == INTERFACE:
            methods.append((container, row, namespace))
    # Both supported read kinds participate in ambiguity detection, including
    # a more-derived 14 alongside an inherited 12. No override is guessed.
    getters = [m for m in methods if m[1]['storage_kind'] in (12, 14)]
    if len(getters) > 1:
        _fail('interface_getter_ambiguous')
    md = {'schema': 1, 'kind': 'current_display_object_method_metadata', 'build_id': BUILD_ID,
        'source': 'native_research', 'item': description, 'class': description['class'],
        'catalog': {'build_id': BUILD_ID, 'traits': hex(current['traits']), 'containers': groups},
        'selected_method_containers': [hex(c['address']) for c in chain],
        'selection_strategy': 'complete_row_ancestry_exact_two_names_only',
        'all_inherited_method_names_requested': False, 'full_slot_ancestry_verified': True,
        'display_bridge_roundtrip_verified': True, 'methods': [], 'product_eligible': False,
        'interface_name_rows': [row for _, row, _ in methods]}
    if not getters:
        view.finish(); md['all_callback_dependencies_rechecked'] = True
        return md, 'supported_interface_getter_missing', rows
    container, row, namespace = getters[0]
    s, t = current['as3'], current['traits']
    table = _ptr(view.q(t + 0xb8, s + 0x28, t, 0xf0), 'method_table')
    backlink, values, count = struct.unpack('<3Q', view.read(table, 24, t + 0xb8, table, 24))
    index = row['offset_or_index']
    if backlink != t or type(index) is not int or not 0 <= index < count <= 2048:
        _fail('method_table_bounds_or_backlink')
    _ptr(values, 'method_values')
    address = values + 32 * index
    raw = view.read(address, 32, table + 8, values, count * 32)
    flags, = struct.unpack_from('<I', raw)
    method_id, upper, declaring = struct.unpack_from('<IIQ', raw, 16)
    row_file, = struct.unpack_from('<Q', bytes.fromhex(row['raw_hex']), 40)
    method = {'binding': row, 'slot_container': hex(container), 'namespace': namespace,
        'qname': {'name': GETTER, 'namespace_address': namespace['address'],
                  'namespace_kind_low4': 0, 'namespace_uri': INTERFACE},
        'metadata_index': index, 'metadata_index_value_address': hex(address),
        'metadata_index_value_hex': raw.hex(), 'value_kind_raw': flags,
        'row_abc_file': hex(row_file), 'state': 'unsupported_current_dispatch',
        'declaring_relationship_verified': False}
    md['methods'] = [method]
    md['method_table'] = {'address': hex(table), 'values': hex(values), 'count': count}
    if flags != 6:
        view.finish(); md['all_callback_dependencies_rechecked'] = True
        return md, 'original_script_getter_not_materialized_or_unsupported', rows
    if declaring + 0x28 not in {c['address'] for c in chain}:
        _fail('declaring_traits_not_current_ancestor')
    view.typed(declaring, address + 24, 0xf0, 'instance_traits')
    name = qualified_class_name(view.read, build_id=BUILD_ID, module_base=view.base,
        traits=declaring, traits_owner_slot=address + 24)
    glob = _ptr(view.q(declaring + 0xe8, address + 24, declaring, 0xf0), 'declaring_global')
    view.typed(glob, declaring + 0xe8, 0x30, 'class')
    gt = _ptr(view.q(glob + 0x28, declaring + 0xe8, glob, 0x30), 'global_traits')
    view.typed(gt, glob + 0x28, 0x108, 'class_object_traits')
    file = _ptr(view.q(gt + 0x100, glob + 0x28, gt, 0x108), 'declaring_file')
    view.typed(file, gt + 0x100, 0x148, 'file')
    if row_file and row_file != file:
        _fail('nonzero_row_and_dispatch_file_mismatch')
    method.update(state='current_abc_method_id_metadata', method_id=method_id,
        unused_upper_dword=upper, declaring_traits=hex(declaring), declaring_relationship_verified=True,
        declaration={'traits': hex(declaring), 'owner_slot': hex(address + 24), 'class': name,
            'global_object': hex(glob), 'global_traits': hex(gt), 'abc_file': hex(file),
            'abc_file_owner_slot': hex(gt + 0x100)},
        row_dispatch_relationship='matching_nonzero_abc_file' if row_file else 'fileless_row_current_ancestor_kind6_dispatch',
        fileless_dispatch_evidence=None if row_file else dict(FILELESS_DISPATCH_EVIDENCE))
    view.finish(); md['all_callback_dependencies_rechecked'] = True
    return md, None, rows


def _getter_symbol(method):
    if method['state'] != 'original_instructions_and_current_names':
        return None
    body, symbols = method['original_body'], method['instruction_symbols']
    header, ins = body['header'], symbols['instructions']
    if (method['binding']['storage_kind'] not in (12, 14) or
            method['accessor_side'] != 'current_getter_metadata_index' or
            [r['name'] for r in ins] != OPS or body['exceptions'] or body['trait_count'] or
            header['max_stack'] != 1 or header['local_count'] != 1 or
            header['max_scope_depth'] != header['init_scope_depth'] + 1 or
            any(r['operands'] for r in ins if r['name'] != 'getproperty') or
            len(ins[3]['operands']) != 1):
        return None
    symbol = ins[3]['multiname']
    if (symbol.get('kind') != 0 or symbol.get('auxiliary') != 0xffffffff or
            symbol.get('string', {}).get('text') != FIELD):
        return None
    return symbol


def read_button_parent_focus(packet, chain, item, *, expected_parent=None,
                             max_reads=6000, max_seconds=3):
    """Read one current named interface getter; unsupported/null stays unknown.

    Both items must already be registered in this current ControlOptionsPacket.
    An expected parent's separate real owner is re-read, not replaced by the
    Button field anchor. No numeric method ID, offset or absolute seed is input.
    """
    if not isinstance(packet, ControlOptionsPacket) or not isinstance(chain, dict):
        _fail('current_packet_and_chain_required')
    if getattr(packet.io, 'phase', None) == 'discovery':
        _fail('uncached_callback_phase_required')
    identity = _identity(item)
    if identity != _identity(packet.instances.get(identity[0])):
        _fail('item_not_registered_in_current_packet')
    expected_identity = None
    if expected_parent is not None:
        expected_identity = _identity(expected_parent)
        if expected_identity != _identity(packet.instances.get(expected_identity[0])):
            _fail('expected_parent_not_registered_in_current_packet')
    io = _Reads(packet.io.read, max_reads, max_seconds)
    view = DomainReader(io.read, packet.base, 2000, max_seconds)
    fresh = ControlOptionsPacket(SimpleNamespace(read=io.read, limits=packet.io.limits), packet.base)
    try:
        current = fresh.instance(identity[0], identity[1], expected=item, wanted_class=BUTTON)
        root_d, root_slot, stage, script, movie = (_number(chain[k]) for k in
            ('root', 'root_owner_slot', 'stage', 'script_root', 'movie'))
        if (root_slot != stage + 0x110 or
                view.q(script + 0x198, movie + 0x18, script, 0x1a0) != stage or
                view.q(stage, script + 0x198, stage, 0x118) != packet.base + 0x04df3478 or
                view.q(stage + 0x110, script + 0x198, stage, 0x118) != root_d):
            _fail('current_stage_root_changed')
        root = fresh.from_display(root_d, root_slot)
        fresh.class_name(root)
        if fresh.nodes[root_d]['parent'] != stage:
            _fail('root_stage_backlink_changed')
        if view.q(current['display'] + 0x20, current['as3'] + 0x88, current['display'], 0xe8) != script:
            _fail('button_script_root_changed')
        button_path = fresh.ascend(current['display'], root_d)
        metadata, reason, rows = _metadata(view, current, fresh.describe(current))
        result = {'schema': 1, 'kind': 'current_button_parent_focus_getter_evidence',
            'build_id': BUILD_ID, 'source': 'native_research', 'state': 'unknown', 'reason': reason,
            'pending': True, 'complete': False, 'item': fresh.describe(current),
            'root': fresh.describe(root), 'chain': dict(chain),
            'button_display_path_to_root': [hex(n['address']) for n in button_path],
            'metadata': metadata, 'original_methods': None, 'runtime_qname': None,
            'field': None, 'parent': None, 'expected_parent_identity_verified': False,
            'getter_field_representation_verified': False, 'current_parent_reference_verified': False,
            'caller_interface_qname_identity_required': True,
            'actual_getter_invoked': False, 'actual_getter_return_value': None,
            'property_lookup_verified': False, 'input_delivery_verified': False,
            'global_focus_verified': False, 'modal_order_verified': False, 'product_eligible': False,
            'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven',
            'caller_current_callback_resource_root_binding_required': True,
            'caller_uncached_recheck_required': True, 'caller_current_owner_recheck_required': True,
            'caller_late_text_validation_required': True, 'caller_native_end_required': True,
            'caller_coordinator_recheck_required': True, 'caller_pre_output_fresh_fence_required': True}
        if reason is None:
            selector = {**SELECTOR, 'storage_kind': metadata['methods'][0]['binding']['storage_kind']}
            original = read_current_object_original_abc(io.read, build_id=BUILD_ID, module_base=packet.base,
                metadata=metadata, selectors=[selector], max_reads=1000, max_seconds=max_seconds,
                max_code_bytes=256)
            result['original_methods'] = original
            method = original['methods'][0]
            symbol = _getter_symbol(method)
            if symbol is None:
                result['reason'] = 'current_getter_body_outside_supported_field_return'
            else:
                dec = method['declaration']
                file, file_slot = _number(dec['abc_file']), _number(dec['abc_file_owner_slot'])
                abc = view.q(file + 0xa0, file_slot, file, 0x148)
                view.typed(abc, file + 0xa0, 0x188, 'abc')
                ns = symbol.get('original_namespace', {})
                kind, uri = ns.get('native_kind'), ns.get('uri_text')
                if type(kind) is not int or not 0 <= kind <= 15 or not isinstance(uri, str):
                    _fail('original_field_namespace_invalid')
                qname = _qname(view, file, file_slot, abc, symbol, FIELD, kind, uri)
                candidates = [(c, r) for c, r in rows if r['name'] == FIELD]
                if len(candidates) != 1:
                    _fail('field_name_missing_or_ambiguous')
                container, row = candidates[0]
                offset = row['offset_or_index']
                if (container != _number(dec['traits']) + 0x28 or row['storage_kind'] != 3 or
                        row['storage'] != 'reference_wrapper' or type(offset) is not int or
                        not 0x90 <= offset <= 4088 or
                        row['name_node'] != qname['interned_name']['node'] or
                        row['namespace_pointer'] != qname['namespace']['address']):
                    _fail('current_field_qname_storage_or_declaring_container_mismatch')
                field_slot = current['as3'] + offset
                raw = io.read(field_slot, 8, current['owner_slot'], current['as3'], offset + 8)
                parent_s, = struct.unpack('<Q', raw)
                result.update(runtime_qname=qname, getter_field_representation_verified=True,
                    field={'binding': row, 'container': hex(container), 'field_address': hex(field_slot),
                        'owner_slot': hex(current['owner_slot']), 'expected_owner': hex(current['as3']),
                        'span': offset + 8, 'raw_hex': raw.hex(), 'value': hex(parent_s)})
                if not parent_s:
                    result['reason'] = 'current_parent_reference_null'
                else:
                    _ptr(parent_s, 'parent_reference')
                    parent = fresh.instance(parent_s, field_slot)
                    fresh.class_name(parent)
                    if parent_s == current['as3']:
                        _fail('self_parent_reference')
                    if view.q(parent['display'] + 0x20, parent_s + 0x88, parent['display'], 0xe8) != script:
                        _fail('parent_script_root_changed')
                    parent_path = fresh.ascend(parent['display'], root_d)
                    if expected_identity is not None:
                        independent = fresh.instance(expected_identity[0], expected_identity[1], expected=expected_parent)
                        fresh.class_name(independent)
                        if any(parent[k] != independent[k] for k in ('as3', 'traits', 'display')):
                            _fail('parent_differs_from_independent_current_scope')
                        result['expected_parent_identity_verified'] = True
                        result['independent_parent'] = fresh.describe(independent)
                    result.update(state='pending_caller_packet_validation', reason=None,
                        parent=fresh.describe(parent), current_parent_reference_verified=True,
                        parent_display_path_to_root=[hex(n['address']) for n in parent_path])
        io.finish()
        result.update(all_helper_callback_dependencies_rechecked=True,
            read_count=io.count, elapsed_seconds=time.monotonic() - io.started)
        io.deadline()
        return result
    except (KeyError, TypeError, AttributeError, struct.error) as error:
        raise ValueError('button_parent_focus_current_evidence_shape_invalid') from error
