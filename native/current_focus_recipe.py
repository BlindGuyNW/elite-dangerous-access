"""Private same-cold compiler for a narrow HMenu focus refresh research plan.

No saved-JSON loader, processes, VM, input, lease, semantic enrollment, or fresh
packet executor. Compilation classifies every cold byte; it does not authorize
old bytes as current. Existing text-refresh and all caller gates remain required.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import struct
from types import MappingProxyType, SimpleNamespace

from elite_access.product_provider import ProductContext
from native.as3_catalog import BUILD_ID, decode_slot_rows
from native.current_menu_probe import identity_key
from native.current_read_fence import CurrentReadFence
from native.module_watch import ModuleWatchReads

_ISSUER = object()


class FocusRecipeUnsupported(ValueError):
    def __init__(self, reason, unclassified=()):
        self.reason = reason
        self.unclassified = tuple(deepcopy(list(unclassified)))
        super().__init__('current_focus_recipe_' + reason)

    def to_record(self):
        return {'complete': False, 'state': 'unsupported', 'reason': self.reason,
                'unclassified': list(self.unclassified), 'product_eligible': False,
                'current_observation_issued': False}


def _fail(reason, entries=()):
    raise FocusRecipeUnsupported(reason, entries)


def _number(value):
    number = int(value, 16) if isinstance(value, str) else value
    if type(number) is not int or not 0 < number < 1 << 47:
        _fail('invalid_address')
    return number


class _ColdByteRanges:
    """Exact contiguous spans of known bytes, with all overlaps compared."""

    def __init__(self, blocks):
        spans = []
        for address, raw in sorted(blocks, key=lambda block: block[0]):
            if type(address) is not int or type(raw) is not bytes:
                _fail('cold_range_type_unsupported')
            if not raw:
                continue
            if spans and address <= spans[-1][0] + len(spans[-1][1]):
                previous, body = spans[-1]
                start = address - previous
                overlap = min(len(body) - start, len(raw))
                if body[start:start + overlap] != raw[:overlap]:
                    _fail('cold_overlapping_bytes_changed')
                if overlap != len(raw):
                    spans[-1] = (previous, body + raw[overlap:])
            else:
                spans.append((address, raw))
        self._spans = tuple(spans)
        self._starts = tuple(address for address, _ in spans)

    def read(self, address, size):
        if size <= 0:
            return b''
        index = bisect_right(self._starts, address) - 1
        if index >= 0:
            start, body = self._spans[index]
            offset = address - start
            if offset + size <= len(body):
                return body[offset:offset + size]
        return None


class _ColdBytes:
    def __init__(self, io):
        blocks = [(key[0], raw) for key, raw in io.saved.items()]
        blocks.extend((address + offset, raw) for (address, _vt, _fields), values in io.objects.items()
                      for (offset, _size), raw in values.items())
        blocks.extend((io.session.module_base + rva, raw) for (rva, _size), raw in io.modules.items())
        self._ranges = _ColdByteRanges(blocks)

    def get(self, address, size):
        raw = self._ranges.read(address, size)
        if raw is None:
            _fail('cold_bytes_missing', [{'address': hex(address), 'size': size}])
        return raw


@dataclass(frozen=True)
class _Role:
    name: str
    address: int
    size: int
    expected: bytes
    owner_slot: int
    owner: int
    metadata_row: int
    binding_identity: tuple = ()


@dataclass(frozen=True)
class _Segment:
    request: tuple
    expected: bytes
    role: str


def _catalogs(value):
    if isinstance(value, dict):
        if value.get('containers') and isinstance(value['containers'], list) and 'slots' in value['containers'][0]:
            yield value
        else:
            for child in value.values():
                yield from _catalogs(child)
    elif isinstance(value, list):
        for child in value:
            yield from _catalogs(child)


def _binding(cold, catalogs, traits, name, kind):
    catalogs = [catalog for catalog in catalogs if _number(catalog['containers'][0]['address']) == traits + 0x28]
    if not catalogs:
        _fail('typed_catalog_missing:' + name)
    candidates = {}
    for catalog in catalogs:
        for group in catalog['containers']:
            for row in group['slots']:
                if row.get('name') == name:
                    previous = candidates.get(_number(row['row_address']))
                    if previous is not None and previous != row:
                        _fail('typed_catalog_copies_disagree:' + name)
                    candidates[_number(row['row_address'])] = row
    if len(candidates) != 1:
        _fail('typed_binding_ambiguous:' + name)
    address, row = next(iter(candidates.items()))
    raw = bytes.fromhex(row['raw_hex'])
    decoded, = decode_slot_rows(raw, 0)
    node = _number(row['name_node'])
    if (len(raw) != 64 or cold.get(address, 64) != raw or decoded['storage_kind'] != kind
            or decoded['offset_or_index'] != row['offset_or_index'] or decoded['name_node'] != node
            or decoded['namespace_pointer'] != _number(row['namespace_pointer'])):
        _fail('typed_binding_bytes_disagree:' + name)
    chars, = struct.unpack('<Q', cold.get(node, 8))
    length, = struct.unpack('<I', cold.get(node + 32, 4))
    if length != len(name.encode('utf-8')) or cold.get(chars, length) != name.encode('utf-8'):
        _fail('typed_binding_name_disagrees:' + name)
    return address, row


def _exact_owned_value(io, cold, address, size, owner, allowed_slots, label):
    keys = [key for key in io.saved if key[0] == address and key[1] == size
            and key[3] == owner and key[2] in allowed_slots]
    if not keys or any(io.saved[key] != cold.get(address, size) for key in keys):
        _fail('typed_owned_value_missing:' + label,
              [{'address': hex(address), 'size': size, 'owner': hex(owner), 'allowed_slots': list(map(hex, allowed_slots))}])
    return keys[0], cold.get(address, size)


def _observe(roles, roster, values):
    if set(values) != {role.name for role in roles} or any(type(values[role.name]) is not bytes
            or len(values[role.name]) != role.size for role in roles):
        _fail('dynamic_sample_set_disagrees')
    pointer, = struct.unpack('<Q', values['current_focus'])
    index, = struct.unpack('<i', values['focused_index'])
    bits = [values['onehot:' + str(position)][0] for position in range(len(roster))]
    if any(value not in (0, 1) for value in bits) or not 0 <= index < len(roster):
        _fail('focus_values_noncanonical_or_outside_roster')
    if bits != [int(position == index) for position in range(len(roster))] or pointer != roster[index]['as3']:
        _fail('named_index_onehot_disagree')
    return {'as3': hex(pointer), 'index_zero_based': index, 'count': len(roster),
            'source': 'same_owned_cold_typed_values', 'product_eligible': False,
            'actual_input_delivery_verified': False}


def _rewrite_owned_keys(source, roles, *, old_focus, focus_address, stable_roster_slot):
    """Conservative alias replacement only when the full exact key exists."""
    dynamic = {address for role in roles for address in range(role.address,role.address+role.size)}
    saved, rewrites, unsupported = {}, [], []
    for key,raw in source.items():
        address,size,slot,owner,span = key
        if any(byte in dynamic for byte in range(slot,slot+8)):
            replacement = (address,size,stable_roster_slot,owner,span)
            if slot != focus_address or owner != old_focus or source.get(replacement) != raw:
                unsupported.append({'reason':'dynamic_owner_without_exact_current_roster_replacement',
                    'request':list(key),'required_existing_request':list(replacement)})
                continue
            rewrites.append({'old_request':list(key),'stable_roster_request':list(replacement),
                'same_raw_sha256':hashlib.sha256(raw).hexdigest()})
            key = replacement
        if key in saved and saved[key] != raw: _fail('rewritten_bytes_conflict')
        saved[key] = raw
    if unsupported: _fail('owner_classification_incomplete',unsupported)
    return saved, rewrites


class _CurrentFocusRecipe:
    def __init__(self, issuer, *, session, context, roles, roster, segments, objects, modules,
                 rewrites, text_refresh, byte_counts, observation, baseline_packet_id):
        if issuer is not _ISSUER:
            _fail('private_cold_compiler_required')
        self._session, self._context = session, context
        self._identity, self._base, self._build = identity_key(session.game), session.module_base, session.build_id
        self._roles, self._roster = tuple(roles), tuple(MappingProxyType(row) for row in roster)
        self._segments, self._objects, self._modules = tuple(segments), tuple(objects), tuple(modules)
        self._rewrites, self._text_refresh = tuple(rewrites), text_refresh
        self._byte_counts, self._observation = dict(byte_counts), dict(observation)
        self._baseline_packet_id, self._retired = baseline_packet_id, False

    def retire(self):
        self._retired = True

    def _require_owner(self, session, context):
        if (self._retired or session is not self._session or context is not self._context
                or identity_key(session.game) != self._identity or session.module_base != self._base
                or session.build_id != self._build or getattr(session, 'closed', False)
                or getattr(session, 'connection_failed', False)):
            _fail('recipe_owner_or_generation_changed')

    def to_record(self):
        # This serialization has no corresponding loader and cannot execute.
        return {'kind': 'private_current_focus_recipe_research', 'classification_complete': True,
            'product_eligible': False, 'current_observation_issued': False, 'fresh_packet_executor_implemented': False,
            'normal_focus_transition_supported': False,
            'selected_roster_input_route_equivalence_verified': False,
            'scope': 'MainMenuApp/HMenuPanel/HMenuGlowButton/exact_current_logical_vector',
            'host_generation': self._context.generation, 'baseline_packet_id': self._baseline_packet_id,
            'dynamic_roles': [{'name': role.name, 'address': hex(role.address), 'size': role.size,
                'cold_raw_hex': role.expected.hex(), 'owner_slot': hex(role.owner_slot), 'owner': hex(role.owner),
                'metadata_row': hex(role.metadata_row),
                'binding_identity': dict(role.binding_identity)} for role in self._roles],
            'cold_typed_observation': deepcopy(self._observation), 'byte_counts': dict(self._byte_counts),
            'owner_rewrites': deepcopy(list(self._rewrites)), 'unclassified': [],
            'heap_segments': [{'request': list(segment.request), 'role': segment.role,
                'expected_sha256': hashlib.sha256(segment.expected).hexdigest()} for segment in self._segments],
            'object_count': len(self._objects), 'module_count': len(self._modules),
            'all_nonfocus_text_recipe_retained': self._text_refresh is not None,
            'caller_gates_required': ['current_registration_root_vector_types', 'all_source_and_collector_hashes',
                'host_stop_generation_identity', 'all_fixed_bytes', 'all_original_metadata_qname_bytes',
                'all_text_values_raw_multisets_and_immediate_rereads', 'reverse_uncached_rechecks',
                'final_owner_chain', 'fresh_native_end', 'clear_old_lease_then_new_ticket'],
            'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven',
            'enabled': None, 'activation_available': None}


def _compile_current_cold(io, result, *, fence, context):
    """Trusted producer hook only: accept its actual completed cold IO/fence.

    An arbitrary report dict cannot construct a recipe. Even successful output
    is a research program, not a host certificate, live sample or semantic item.
    """
    if (type(io) is not ModuleWatchReads or type(fence) is not CurrentReadFence or type(result) is not dict
            or type(context) is not ProductContext or fence.session is not io.session
            or io.session.packet_id is not None or fence.retired or result.get('complete') is not True
            or result.get('candidate_count') != 1 or result.get('request_count') != io.count
            or identity_key(result['game']) != identity_key(io.session.game)
            or context.pid != result['game']['pid'] or context.creation != result['game']['creation']
            or context.executable != result['game']['path']
            or context.session_id != result['session_id'] or context.build_id != BUILD_ID
            or type(context.generation) is not int or context.generation < 1 or io.session.build_id != BUILD_ID
            or int(result['module_base'],0) != io.session.module_base
            or fence.baseline_packet_id != result['packet_end']['packet_id']
            or result['packet_end'].get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3'
            or result['packet_end'].get('validated') is not True or result['packet_end'].get('pending') is not False):
        _fail('actual_owned_completed_cold_required')
    candidate, = result['candidates']; detail = candidate['details']
    menu, artifacts, scope = detail['menu'], detail['artifacts'], detail['focus_input_scope']
    renderer = artifacts['renderer-summary.json']; controls = renderer['controls']
    if (candidate['root_class'] != 'MainMenuApp' or (menu['status'],menu['view_class']) not in (
                ('supported_help','components.panels::HMenuPanel'),
                ('supported_options','components.panels::HMenuPanelThin'))
            or detail.get('named_and_content_focus_agree') is not True
            or not scope.get('get_focus_field_representation_verified')
            or not scope.get('bubble_original_control_flow_verified')
            or not scope.get('all_helper_callback_dependencies_rechecked')
            or not 1 <= len(controls) <= 32 or fence.text_refresh is None):
        _fail('unsupported_typed_scope')
    cold = _ColdBytes(io)
    vector = renderer['logical_renderer_vector']
    data, count = _number(vector['data']), vector['count']
    if (count != len(controls) or vector['order_source'] != 'current_visible_item_renderers_vector'
            or vector['current_display_membership_verified'] is not True or len(vector['elements']) != count):
        _fail('typed_vector_disagrees')
    vector_address = _number(vector['address'])
    if (cold.get(vector_address,8) != struct.pack('<Q',io.session.module_base + 0x04e02a60)
            or cold.get(vector_address+0x40,8) != struct.pack('<Q',io.session.module_base + 0x04e02158)
            or cold.get(vector_address+0x58,16) != struct.pack('<QQ',data,count)):
        _fail('typed_vector_header_bytes_disagree')
    roster = []
    for position, (control, element) in enumerate(zip(controls, vector['elements'])):
        s, t, display = (_number(control[key]) for key in ('as3','traits','display'))
        value = cold.get(data + position * 32, 32)
        flags, = struct.unpack_from('<I', value); pointer, = struct.unpack_from('<Q', value, 16)
        if (control['class']['qualified_name'] != 'components::HMenuGlowButton'
                or control['index_zero_based'] != position or element['index_zero_based'] != position
                or _number(element['value_address']) != data + position * 32
                or pointer != s or flags & 0x1f != 0x0c or flags & 0x200
                or _number(element['as3']) != s or _number(element['display']) != display
                or _number(control['as3_owner_slot']) != data + position * 32 + 16):
            _fail('typed_roster_identity_or_owner_disagrees')
        roster.append({'as3':s, 'traits':t, 'display':display, 'slot':data + position * 32 + 16})
    if len({row['as3'] for row in roster}) != count or len({row['display'] for row in roster}) != count:
        _fail('duplicate_roster')
    catalogs = list(_catalogs(artifacts))
    def binding_identity(row, source):
        return (('name_node',row['name_node']), ('namespace_pointer',row['namespace_pointer']),
            ('declaring_file',hex(struct.unpack_from('<Q',bytes.fromhex(row['raw_hex']),40)[0])),
            ('row_sha256',hashlib.sha256(bytes.fromhex(row['raw_hex'])).hexdigest()),
            ('source',source))
    manager = scope['current_instance']; current = scope['current_fields']['_currentFocus']
    manager_s = _number(manager['as3']); focus_address = _number(current['address'])
    row = current['binding']; row_address = _number(row['row_address'])
    raw = bytes.fromhex(row['raw_hex']); decoded, = decode_slot_rows(raw,0)
    qname = current['runtime_qname']
    if (cold.get(row_address,64) != raw or decoded['storage_kind'] != 3
            or focus_address != manager_s + decoded['offset_or_index']
            or _number(current['owner']) != manager_s or _number(current['owner_slot']) != _number(manager['owner_slot'])
            or current.get('current_qname_pointer_identity_verified') is not True
            or decoded['name_node'] != _number(qname['interned_name']['node'])
            or decoded['namespace_pointer'] != _number(qname['namespace']['address'])):
        _fail('current_focus_binding_disagrees')
    focus_key, focus_raw = _exact_owned_value(io,cold,focus_address,8,manager_s,{_number(manager['owner_slot'])},'current_focus')
    roles = [_Role('current_focus',focus_address,8,focus_raw,focus_key[2],manager_s,row_address,
        binding_identity(row,'current_getFocus_original_qname_and_slot'))]
    menu_item = renderer['nodes'][1]
    if menu_item['class']['qualified_name'] != 'core.components::HMenu':
        _fail('typed_hmenu_missing')
    menu_s, menu_t, menu_slot = (_number(menu_item[key]) for key in ('as3','traits','owner_slot'))
    index_row_address, index_row = _binding(cold,catalogs,menu_t,'_focusedIndex',6)
    address = menu_s + index_row['offset_or_index']
    key, raw = _exact_owned_value(io,cold,address,4,menu_s,{menu_slot},'focused_index')
    roles.append(_Role('focused_index',address,4,raw,key[2],menu_s,index_row_address,
        binding_identity(index_row,'same_cold_typed_HMenu_catalog_field')))
    for position,(control,item) in enumerate(zip(controls,roster)):
        row_address,row = _binding(cold,catalogs,item['traits'],'_isFocused',5)
        field = control['fields']['_isFocused']
        if _number(field['row_address']) != row_address or _number(field['offset']) != row['offset_or_index']:
            _fail('onehot_binding_disagrees')
        address = item['as3'] + row['offset_or_index']
        key,raw = _exact_owned_value(io,cold,address,1,item['as3'],{item['slot']},'onehot')
        roles.append(_Role('onehot:'+str(position),address,1,raw,key[2],item['as3'],row_address,
            binding_identity(row,'same_cold_typed_HMenuGlowButton_catalog_field')))
    role_at = {}
    for role in roles:
        for address in range(role.address,role.address+role.size):
            if address in role_at: _fail('dynamic_roles_overlap')
            role_at[address] = role.name
    observation = _observe(roles,roster,{role.name:role.expected for role in roles})
    old_focus = int(observation['as3'],16)
    old_roster = next(row for row in roster if row['as3']==old_focus)
    if _number(detail['named_focus']['current_focus']['as3']) != old_focus:
        _fail('cold_named_focus_disagrees')
    saved,rewrites = _rewrite_owned_keys(io.saved,roles,old_focus=old_focus,
        focus_address=focus_address,stable_roster_slot=old_roster['slot'])
    text = fence.text_refresh
    from native.current_text_fence import current_text_exact_ranges
    if not text.matches_source(io.saved,fence.baseline_packet_id,other_exact_ranges=current_text_exact_ranges(io)):
        _fail('original_text_recipe_disagrees')
    expected_texts = [control['label'] for control in controls]
    expected_texts.extend(control['description'] for control in controls if control.get('description_state') != 'absent')
    if Counter(field.text for field in text.fields) != Counter(expected_texts):
        _fail('all_roster_text_recipes_not_retained')
    original_heap,original_objects,original_modules = CurrentReadFence._compile(io,excluded=text.dynamic_keys)
    original_requests = (tuple(('module',(rva,len(raw)),raw,len(raw)) for rva,raw in original_modules)
        + tuple(('read',row.request,row.expected,len(row.expected)) for row in original_heap)
        + tuple(('object',(row.address,row.vtable_rva,row.fields),dict(zip(row.fields,row.expected)),
                 sum(map(len,row.expected))) for row in original_objects))
    if original_requests != fence._requests:
        _fail('cold_ledger_changed_since_fence_compilation')
    for key in text.dynamic_keys:
        if key not in saved or any(address in role_at for address in range(key[0],key[0]+key[1])):
            _fail('text_focus_role_or_owner_overlap')
    proxy = SimpleNamespace(saved=saved,objects=io.objects,modules=io.modules,session=io.session)
    heap,objects,modules = CurrentReadFence._compile(proxy,excluded=text.dynamic_keys)
    unsupported = []
    for obj in objects:
        for offset,size in obj.fields:
            if any(address in role_at for address in range(obj.address+offset,obj.address+offset+size)):
                unsupported.append({'reason':'dynamic_role_inside_object_snapshot','address':hex(obj.address+offset),'size':size})
    if unsupported: _fail('byte_classification_incomplete',unsupported)
    segments,counts = [],Counter()
    for block in heap:
        offset = 0
        while offset < len(block.expected):
            start = offset; role = role_at.get(block.address+offset,'fixed')
            offset += 1
            while offset < len(block.expected) and role_at.get(block.address+offset,'fixed') == role: offset += 1
            raw = block.expected[start:offset]
            segments.append(_Segment((block.address+start,len(raw),block.slot,block.owner,block.span),raw,role))
            counts[role] += len(raw)
    counts['existing_text_recipe_bytes'] = sum(len(saved[key]) for key in text.dynamic_keys)
    counts['fixed_object_field_bytes'] = sum(sum(len(raw) for raw in obj.expected) for obj in objects)
    counts['fixed_module_bytes'] = sum(len(raw) for _rva,raw in modules)
    for role in roles:
        if not any(segment.role==role.name for segment in segments):
            _fail('dynamic_role_not_accounted', [{'role':role.name}])
    return _CurrentFocusRecipe(_ISSUER,session=io.session,context=context,roles=roles,roster=roster,
        segments=segments,objects=objects,modules=modules,rewrites=rewrites,text_refresh=text,
        byte_counts=counts,observation=observation,baseline_packet_id=fence.baseline_packet_id)
