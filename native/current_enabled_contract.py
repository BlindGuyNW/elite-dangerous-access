"""One-packet research for the current named button's enabled accessors.

Current rows select original bodies without executing them. A direct getter
profile can connect a canonical field byte. The caller still owns all outer
uncached dependency, source, coordinator and native-end acceptance checks.
"""
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import struct
from types import SimpleNamespace

from native.abc_input_instructions import decode_input_instructions, read_input_instruction_symbols
from native.abc_original_body import OriginalABC, OriginalABCError
from native.as3_catalog import BUILD_ID, decode_slot_rows, qualified_class_name
from native.as3_object_reference import GENERIC_INSTANCE_VTABLE
from native.current_home_select_predicate import _exact_rows, _field
from native.current_input_method_link import LEAF_CLASSES, _LinkReads, _current_leaf, _resolve, _same_item
from native.current_named_original_method import _dispatch
from native.current_object_methods import _containers, _number
from native.current_object_original_abc import GETTER_STORAGE_EVIDENCE
from native.focus_input_scope import _symbol
from native.focus_manager_domain import LIMIT, VT, _ptr
from native.help_menu_probe import HelpPacket
from native.module_watch import ModuleWatchReads
from native.registered_ui import RegisteredResourceChain


MAX_READS = 1800
MAX_SECONDS = 3
MAX_CODE_BYTES = 1024
FULL_MENU_SCOPES = ('supported_home', 'supported_help', 'supported_options')
PLAIN_MENU_SCOPES = ('supported_home', 'supported_options')
_READ_ENTRY_RVA = 0x36e1c8
_READ_ENTRY = bytes.fromhex(
    '8b014c8bf28b5104498bf1c1e015498bf8c1f81bffc84863da83f80d0f8711050000'
    '4c8d050f1ec9ff4898418b8c801ce736004903c8ffe1')
_READ_TABLE_RVA = 0x36e71c
_READ_BRANCH_RVA = 0x36e402
_READ_BRANCH = bytes.fromhex('498b4928e8956f06008bd34533c048c1e20548035008448b0a')
_WRITE_TABLE_RVA = 0x36f6ec
_WRITE_BRANCH_RVA = 0x36f25e
_WRITE_BRANCH = bytes.fromhex('488b4f28e8396106008d4b01448bc149c1e0054c034008458b08')
_SIGNAL_REFERENCE_BRANCHES = {
    3: (0x36e234, bytes.fromhex('8bcb488bd74803cee85f72060041c60601e9b5040000')),
    4: (0x36e24a, bytes.fromhex(
        '8bd34803d60f8463040000488b124885d27425488b42280fb68888000000c0e905'
        'f6c10175054885d2740d8b4208ffc025ffffff8f8942088327ec830f0c488955c0'
        '0f1045c041c606010f114710e962040000')),
}
_SIGNAL_KIND3_CONSUMER_RVA = 0x3d54a0
_SIGNAL_KIND3_CONSUMER = bytes.fromhex(
    '4883ec384c8bc2488b114885d2744a8b014883e2fc83e002741183f8027546498bc84883c438'
    'e945d200004885d2740d8b4208ffc025ffffff8f894208418320ec4183080c4889542420'
    '0f10442420410f1140104883c438c3498bc84883c438e99b4800004883c438c3')


def _fail(reason):
    raise ValueError('current_enabled_contract_' + reason)


class _EnabledReads(_LinkReads):
    def __init__(self, read, module_read, base, *, current, batch_recheck=None, namespace_io=None):
        super().__init__(read, base, MAX_READS, MAX_SECONDS, current=current,
                         batch_recheck=batch_recheck)
        self._module_read = module_read
        self.module_dependencies = {}
        self._namespace_io = namespace_io
        self._namespace_files = {}
        self._namespace_used = {}

    def lookup_abc_namespace(self, file, file_slot, table, hash_value, match):
        if self._namespace_io is not None and table:
            key = table, 16, file + 0x38, table, 16
            if self._namespace_files.setdefault(key, file_slot) != file_slot:
                _fail('namespace_file_owner_changed')
        return super().lookup_abc_namespace(file, file_slot, table, hash_value, match)

    def _read_native(self, *key):
        file_slot = self._namespace_files.get(key)
        if file_slot is None:
            return super()._read_native(*key)
        self._current()
        original, used = self._namespace_io._abc_namespace_count(key, file_slot)
        self._current()
        self._namespace_used[key] = used
        return original

    def confirm_abc_namespace(self, lookup):
        if self._namespace_io is not None:
            table, slot = (_number(lookup[name]) for name in ('table', 'owner_slot'))
            key = table, 16, slot, table, 16
            self._namespace_io._confirm_abc_namespace_count(key, len(lookup['entries']), self._namespace_used[key])

    def module(self, rva, size):
        self._current()
        self.deadline()
        if self.count >= self.maximum:
            _fail('module_read_limit')
        self.count += 1
        raw = self._module_read(rva, size)
        self._current()
        self.deadline()
        if type(raw) is not bytes or len(raw) != size or self.module_dependencies.setdefault((rva, size), raw) != raw:
            _fail('module_read_changed')
        return raw

    def finish(self):
        super().finish()
        for key in reversed(tuple(self.module_dependencies)):
            self.module(*key)


def _setter_abi(view):
    targets = struct.unpack('<14I', view.module(_WRITE_TABLE_RVA, 56))
    if (targets[12] != _WRITE_BRANCH_RVA or targets[13] != _WRITE_BRANCH_RVA or
            view.module(_WRITE_BRANCH_RVA, len(_WRITE_BRANCH)) != _WRITE_BRANCH):
        _fail('setter_write_abi_disagrees')
    return {'build_id': BUILD_ID, 'storage_kinds': [13, 14], 'index_delta': 1,
            'write_table_rva': hex(_WRITE_TABLE_RVA), 'write_branch_rva': hex(_WRITE_BRANCH_RVA),
            'branch_sha256': hashlib.sha256(_WRITE_BRANCH).hexdigest(), 'executed': False}


def _alias_getter_abi(view):
    targets = struct.unpack('<14I', view.module(_READ_TABLE_RVA, 56))
    if (targets[11] != _READ_BRANCH_RVA or targets[13] != _READ_BRANCH_RVA or
            view.module(_READ_ENTRY_RVA, len(_READ_ENTRY)) != _READ_ENTRY or
            view.module(_READ_BRANCH_RVA, len(_READ_BRANCH)) != _READ_BRANCH):
        _fail('alias_getter_read_abi_disagrees')
    return {'build_id': BUILD_ID, 'storage_kinds': [12, 14], 'index_delta': 0,
            'read_table_rva': hex(_READ_TABLE_RVA), 'read_entry_rva': hex(_READ_ENTRY_RVA),
            'read_entry_sha256': hashlib.sha256(_READ_ENTRY).hexdigest(),
            'read_branch_rva': hex(_READ_BRANCH_RVA),
            'branch_sha256': hashlib.sha256(_READ_BRANCH).hexdigest(), 'executed': False}


def _rows(view, chain):
    """Find all current public enabled rows, including unsupported storage."""
    matches = []
    for group in chain:
        table, count, container = (group[k] for k in ('rows', 'count', 'address'))
        size = count * 64
        for start in range(0, size, 4096):
            raw = view.read(table + start, min(4096, size-start), container+16, table, size)
            for row in decode_slot_rows(raw, group['base_index'] + start//64):
                node = row['name_node']
                if not node:
                    continue
                relative = row['relative_index'] + start//64
                address = table + 64*relative
                length, = struct.unpack('<I', view.read(node+32, 4, address, node, 40))
                if length != len('enabled') or view.string(node, address)['text'] != 'enabled':
                    continue
                namespace = view.namespace(row['namespace_pointer'], address+24)
                if namespace['kind_low4'] == 0 and namespace['uri']['text'] == '':
                    row.update(name='enabled', row_address=hex(address), relative_index=relative,
                        slot_container=hex(container), name_node=hex(node), namespace=namespace,
                        namespace_pointer=hex(row['namespace_pointer']))
                    matches.append(row)
    return matches


def _linked_accessor_aliases(rows, chain):
    """Recognize the bounded two-container link shape without choosing a VM winner."""
    if len(rows) != 4 or chain is None:
        return None
    ordered = sorted(rows, key=lambda row: row['index'])
    if [row['storage_kind'] for row in ordered] != [12, 14, 14, 14]:
        return None
    groups = {_number(group['address']): group for group in chain}
    owners = [_number(row['slot_container']) for row in ordered]
    parent, child = groups.get(owners[0]), groups.get(owners[2])
    if (owners[0] != owners[1] or owners[2] != owners[3] or
            parent is None or child is None or child is parent or child['parent'] != parent['address']):
        return None
    index = [row['index'] for row in ordered]
    if index[1] != index[0] + 1 or index[3] != index[2] + 1 or index[2] <= index[1]:
        return None
    previous = [-1, *index[:-1]]
    common = None
    for row, group, next_index in zip(ordered, (parent, parent, child, child), previous):
        relative = row['relative_index']
        if (not 0 <= relative < group['count'] or row['index'] != group['base_index'] + relative or
                _number(row['row_address']) != group['rows'] + 64 * relative):
            return None
        raw = bytes.fromhex(row['raw_hex'])
        parsed, = decode_slot_rows(raw, row['index'])
        if (row['name'] != 'enabled' or row['namespace']['kind_low4'] != 0 or
                row['namespace']['uri']['text'] != '' or
                _number(row['namespace']['address']) != parsed['namespace_pointer'] or
                _number(row['namespace']['owner_slot']) != _number(row['row_address']) + 24 or
                parsed['name_node'] != _number(row['name_node']) or
                parsed['namespace_pointer'] != _number(row['namespace_pointer']) or
                any(parsed[key] != row[key] for key in ('flags', 'storage_kind', 'offset_or_index')) or
                row['next_index'] != next_index or parsed['next_index'] != next_index):
            return None
        # Exact row bytes are invariant except for the linked index and storage bits.
        signature = (raw[:8], parsed['flags'] & ~(31 << 6), raw[20:])
        if common is None:
            common = signature
        elif signature != common:
            return None
    return ordered


def _accessor_shape(rows, chain=None):
    by_kind = {row['storage_kind']: row for row in rows}
    if len(rows) != len(by_kind) or not set(by_kind) <= {12, 13, 14}:
        aliases = _linked_accessor_aliases(rows, chain)
        if aliases is not None:
            return aliases, aliases[1]
        _fail('public_enabled_rows_ambiguous')
    getters = [by_kind[kind] for kind in (12, 14) if kind in by_kind]
    if not getters:
        _fail('public_enabled_getter_missing')
    getter = getters[0]
    keys = ('name_node', 'namespace_pointer', 'slot_container', 'offset_or_index')
    if any(any(row[key] != getter[key] for key in keys) or
           bytes.fromhex(row['raw_hex'])[32:48] != bytes.fromhex(getter['raw_hex'])[32:48]
           for row in rows):
        _fail('public_enabled_accessor_rows_disagree')
    setter = by_kind.get(14, by_kind.get(13))
    return getters, setter


def _setter_dispatch(view, chain, table, getter, binding):
    """Read the original owned row before applying the separately verified ABI."""
    groups = [group for group in chain if group['address'] == _number(binding['slot_container'])]
    if len(groups) != 1:
        _fail('setter_slot_container_disagrees')
    group = groups[0]
    relative = binding['relative_index']
    address = _number(binding['row_address'])
    if not 0 <= relative < group['count'] or address != group['rows'] + 64*relative:
        _fail('setter_slot_owner_disagrees')
    raw = view.read(address, 64, group['address']+16, group['rows'], group['count']*64)
    if raw != bytes.fromhex(binding['raw_hex']):
        _fail('setter_original_row_changed')
    row, = decode_slot_rows(raw, 0)
    if (row['storage_kind'] not in (13, 14) or row['storage_kind'] != binding['storage_kind'] or
            row['offset_or_index'] != binding['offset_or_index'] or
            row['name_node'] != _number(binding['name_node']) or
            row['namespace_pointer'] != _number(binding['namespace_pointer'])):
        _fail('setter_original_row_disagrees')
    abi = _setter_abi(view)
    index = row['offset_or_index'] + abi['index_delta']
    count, values = table['count'], _number(table['values'])
    if not 0 <= row['offset_or_index'] < index < count <= 2048:
        _fail('setter_dispatch_index_out_of_bounds')
    slot = values + 32*index
    raw_value = view.read(slot, 32, _number(table['address'])+8, values, count*32)
    if struct.unpack_from('<I', raw_value)[0] != 6:
        _fail('setter_dispatch_is_not_script_kind6')
    method_id, unused, declaring = struct.unpack_from('<IIQ', raw_value, 16)
    getter_decl = getter['declaration']
    if method_id == getter['method_id'] or declaring != _number(getter_decl['traits']):
        _fail('enabled_setter_declaration_disagrees')
    view.typed(declaring, slot+24, 0xf0, 'instance_traits')
    glob = _ptr(view.q(declaring+0xe8, slot+24, declaring, 0xf0), 'setter_class')
    view.typed(glob, declaring+0xe8, 0x30, 'class')
    gt = _ptr(view.q(glob+0x28, declaring+0xe8, glob, 0x30), 'setter_class_traits')
    view.typed(gt, glob+0x28, 0x108, 'class_object_traits')
    file = _ptr(view.q(gt+0x100, glob+0x28, gt, 0x108), 'setter_file')
    view.typed(file, gt+0x100, 0x148, 'file')
    row_file, = struct.unpack_from('<Q', raw, 40)
    if file != _number(getter_decl['abc_file']) or row_file not in (0, file):
        _fail('enabled_setter_file_disagrees')
    return {'method_id': method_id, 'unused_upper_dword': unused, 'selected_value_index': index,
            'selected_value_raw_hex': raw_value.hex(), 'selected_value_address': hex(slot),
            'base_binding': binding, 'write_index_evidence': abi,
            'row_file_relationship': ('matching_nonzero_abc_file' if row_file else
                'fileless_row_current_write_value_same_verified_ancestor_and_abc'),
            'declaration': {**getter_decl, 'owner_slot': hex(slot+24), 'global_object': hex(glob),
                            'global_traits': hex(gt), 'abc_file_owner_slot': hex(gt+0x100)}}


def _original(view, dispatch, budget):
    declaration = dispatch['declaration']
    original = OriginalABC(view.read, build_id=BUILD_ID, module_base=view.base,
        abc_file=_number(declaration['abc_file']), file_owner_slot=_number(declaration['abc_file_owner_slot']),
        max_reads=MAX_READS, max_seconds=MAX_SECONDS)
    body = original.method(dispatch['method_id'], max_code_bytes=budget)
    try:
        symbols = read_input_instruction_symbols(original, body)
    except OriginalABCError as error:
        # Preserve an owned original with an unsupported opcode. Dependency,
        # time, constant-pool and integrity errors still reject the packet.
        if not str(error).startswith('input_opcode_unsupported:'):
            raise
        symbols = None
        instruction_error = str(error)
    else:
        instruction_error = None
    return {'dispatch': dispatch, 'original_body': body, 'instruction_symbols': symbols,
            'instruction_error': instruction_error, 'original_file': original.evidence()}


def _verified_instructions(method):
    body, symbols = method['original_body'], method['instruction_symbols']
    if symbols is None or body['exceptions'] or body['trait_count'] or not body['original_runtime_cursor_verified']:
        return None
    code = bytes.fromhex(body['code_hex'])
    decoded = decode_input_instructions(code)
    if (body['header']['code_length'] != len(code) or body['code_sha256'] != hashlib.sha256(code).hexdigest()
            or any(row.get(key) != expected.get(key) for row, expected in zip(symbols['instructions'], decoded)
                   for key in ('offset', 'end', 'opcode', 'name', 'operands', 'target'))
            or len(symbols['instructions']) != len(decoded)):
        _fail('original_instruction_disagrees')
    return decoded, symbols['instructions']


def _direct_property(method, *, setter=False):
    checked = _verified_instructions(method)
    if checked is None:
        return None
    decoded, symbols = checked
    expected = (['getlocal0', 'pushscope', 'getlocal0', 'getlocal1', 'setproperty', 'returnvoid'] if setter
                else ['getlocal0', 'pushscope', 'getlocal0', 'getproperty', 'returnvalue'])
    header = method['original_body']['header']
    if ([row['name'] for row in decoded] != expected or
            header['local_count'] != (2 if setter else 1) or
            header['max_stack'] != (2 if setter else 1) or
            header['max_scope_depth'] != header['init_scope_depth'] + 1):
        return None
    row = symbols[4 if setter else 3]
    declaration = method['dispatch']['declaration']['class']
    uri = declaration['namespace'] + ':' + declaration['name']
    try:
        symbol = _symbol(row, '_enabled', kind=1, uri=uri)
    except ValueError:
        return None
    return symbol, uri


def _direct_field(view, chain, item, method, *, setter=False):
    property_ref = _direct_property(method, setter=setter)
    if property_ref is None:
        return None
    symbol, uri = property_ref
    declaration = method['dispatch']['declaration']
    qname = _resolve(view, declaration, [(symbol, '_enabled', 1, uri)])['_enabled']
    row, = _exact_rows(view, chain, qname, '_enabled', (5,))
    field = _field(view, item, row, 1, _number(declaration['abc_file']))
    if field['raw_hex'] not in ('00', '01'):
        _fail('enabled_field_noncanonical_boolean')
    return {'qname': qname, 'field': field, 'raw_value': field['raw_hex'] == '01'}


def _signal_operands(setter, consumed):
    if setter is None or consumed is None:
        return None
    checked = _verified_instructions(setter)
    if checked is None:
        return None
    decoded, symbols = checked
    header = setter['original_body']['header']
    cls = setter['dispatch']['declaration']['class']
    if ([row['name'] for row in decoded] != [
            'getlocal0', 'pushscope', 'getlocal0', 'getproperty', 'getlocal1', 'ifne', 'returnvoid',
            'getlocal0', 'getlocal1', 'initproperty', 'getlocal0', 'getproperty', 'getlocal0',
            'callpropvoid', 'returnvoid'] or decoded[5]['target'] != decoded[7]['offset'] or
            decoded[13]['operands'][1] != 1 or cls['qualified_name'] != 'core.components::UIComponent' or
            header['max_stack'] != 2 or header['local_count'] != 2 or
            header['max_scope_depth'] != header['init_scope_depth'] + 1):
        return None
    uri = 'core.components:UIComponent'
    prior = _symbol(symbols[3], '_enabled', kind=1, uri=uri)
    assigned = _symbol(symbols[9], '_enabled', kind=1, uri=uri)
    state = _symbol(symbols[11], '_stateChanged', kind=1, uri=uri)
    dispatch = _symbol(symbols[13], 'dispatch', kind=0)
    if (any(symbol['index'] != decoded[index]['operands'][0] for symbol, index in
            ((prior, 3), (assigned, 9), (state, 11), (dispatch, 13))) or
            prior != assigned or prior != consumed['qname']['original']):
        _fail('state_signal_setter_operand_disagrees')
    return state, dispatch


def _signal_reference_abi(view, kind):
    rva, branch = _SIGNAL_REFERENCE_BRANCHES[kind]
    targets = struct.unpack('<14I', view.module(_READ_TABLE_RVA, 56))
    if (targets[kind-1] != rva or view.module(_READ_ENTRY_RVA, len(_READ_ENTRY)) != _READ_ENTRY or
            view.module(rva, len(branch)) != branch):
        _fail('state_signal_reference_read_abi_disagrees')
    proof = {'storage_kind': kind, 'table_rva': hex(_READ_TABLE_RVA), 'entry_rva': hex(_READ_ENTRY_RVA),
             'branch_rva': hex(rva), 'branch_sha256': hashlib.sha256(branch).hexdigest()}
    if kind == 3:
        raw = view.module(_SIGNAL_KIND3_CONSUMER_RVA, len(_SIGNAL_KIND3_CONSUMER))
        if raw != _SIGNAL_KIND3_CONSUMER:
            _fail('state_signal_reference_read_abi_disagrees')
        proof.update(consumer_rva=hex(_SIGNAL_KIND3_CONSUMER_RVA), consumer_sha256=hashlib.sha256(raw).hexdigest())
    return proof


def _state_signal(view, chain, item, getter, setter, consumed):
    """Follow the current setter's sole outgoing method operand without calling it."""
    result = {'kind': 'current_enabled_state_signal_research', 'state': 'setter_profile_unsupported',
              'function_executed': False, 'property_lookup_verified': False,
              'notification_delivery_verified': False, 'product_eligible': False,
              'enabled': None, 'activation_available': None}
    operands = _signal_operands(setter, consumed)
    if operands is None:
        return result
    state_symbol, dispatch_symbol = operands
    declaration = setter['dispatch']['declaration']
    qname = _resolve(view, declaration, [(state_symbol, '_stateChanged', 1, 'core.components:UIComponent')])['_stateChanged']
    # Scan all representable kinds to keep the unsupported row as evidence.
    # Only the two explicitly proved storage representations can supply a reference.
    row, = _exact_rows(view, chain, qname, '_stateChanged', range(-16, 16))
    if _number(row['slot_container']) != _number(declaration['traits']) + 0x28:
        _fail('state_signal_field_declaring_container_disagrees')
    kind = row['storage_kind']
    result.update(state_qname=qname, state_binding=row, original_dispatch_operand=dispatch_symbol)
    if kind not in _SIGNAL_REFERENCE_BRANCHES:
        return {**result, 'state': 'field_storage_unsupported'}
    field = _field(view, item, row, 8, _number(declaration['abc_file']))
    result.update(field=field, reference_read_abi=_signal_reference_abi(view, kind))
    reference = int.from_bytes(bytes.fromhex(field['raw_hex']), 'little')
    if not reference:
        return {**result, 'state': 'reference_null'}
    if reference >= LIMIT or reference % 8:
        return {**result, 'state': 'reference_representation_unsupported'}

    owner = _number(field['address'])
    vtable = view.q(reference, owner, reference, 0x30)
    result.update(receiver_header={'as3': hex(reference), 'owner_slot': hex(owner), 'vtable': hex(vtable)})
    if vtable != view.base + GENERIC_INSTANCE_VTABLE:
        return {**result, 'state': 'receiver_layout_unsupported'}
    traits = _ptr(view.q(reference + 0x28, owner, reference, 0x30), 'state_signal_traits')
    traits_slot = reference + 0x28
    if view.q(traits, traits_slot, traits, 0xf0) != view.base + VT['instance_traits']:
        return {**result, 'state': 'receiver_traits_layout_unsupported'}
    cls = qualified_class_name(view.read, build_id=BUILD_ID, module_base=view.base,
                               traits=traits, traits_owner_slot=traits_slot)
    receiver_chain = _containers(view, traits, reference)
    dispatch_qname = _resolve(view, declaration, [(dispatch_symbol, 'dispatch', 0, '')])['dispatch']
    binding, = _exact_rows(view, receiver_chain, dispatch_qname, 'dispatch', (11,))
    table, dispatch = _dispatch(view, traits, reference, receiver_chain, binding)
    remaining = MAX_CODE_BYTES - sum(method['original_body']['header']['code_length'] for method in (getter, setter))
    if remaining < 1:
        _fail('state_signal_combined_code_budget_exhausted')
    original = _original(view, dispatch, remaining)
    return {**result, 'state': 'dispatch_original_observed', 'receiver_class': cls,
            'dispatch_qname': dispatch_qname, 'dispatch_binding': binding,
            'method_table': table, 'dispatch': original}


def _collect(view, item, *, state_signal=False, local_value=False, _class_reader=None):
    s, _owner, traits, _display = _same_item(item)
    chain = _containers(view, traits, s)
    rows = _rows(view, chain)
    getters, setter_row = _accessor_shape(rows, chain)
    # Only the narrow linked shape can yield four getter candidates.
    alias_abi = _alias_getter_abi(view) if len(getters) == 4 else None
    options = {} if _class_reader is None else {'_class_reader': _class_reader}
    table, get = _dispatch(view, traits, s, chain, getters[0], **options)
    for row in getters[1:]:
        if _dispatch(view, traits, s, chain, row, **options) != (table, get):
            _fail('enabled_getter_alias_dispatch_disagrees')
    getter = _original(view, get, MAX_CODE_BYTES)
    setter = None
    setter_state = 'no_same_qname_write_side'
    aliases = {}
    if setter_row is not None:
        budget = MAX_CODE_BYTES - getter['original_body']['header']['code_length']
        if budget < 1:
            _fail('accessor_combined_code_budget_exhausted')
        put = _setter_dispatch(view, chain, table, get, setter_row)
        if alias_abi is not None:
            write_candidates = [put]
            expected = {key: value for key, value in put.items() if key != 'base_binding'}
            for row in getters[2:]:
                candidate = _setter_dispatch(view, chain, table, get, row)
                if {key: value for key, value in candidate.items() if key != 'base_binding'} != expected:
                    _fail('enabled_setter_alias_dispatch_disagrees')
                write_candidates.append(candidate)
            aliases['accessor_alias_evidence'] = {
                'kind': 'same_current_dispatch_candidate_set',
                'getter_read_abi': alias_abi, 'getter_candidates': getters,
                'write_candidates': write_candidates, 'lookup_priority_verified': False,
                'representative_write_row_index': setter_row['index'],
                'slot_containers': [group for group in chain
                    if hex(group['address']) in {row['slot_container'] for row in getters}],
            }
        setter = _original(view, put, budget)
        setter_state = ('same_packet_shared_candidate_original_body' if alias_abi is not None
                        else 'same_packet_original_body')
    consumed = _direct_field(view, chain, item, getter)
    assigned = _direct_field(view, chain, item, setter, setter=True) if setter else None
    if consumed is not None and assigned is not None and consumed['field'] != assigned['field']:
        _fail('enabled_getter_setter_direct_field_disagrees')
    if state_signal:
        aliases['state_signal'] = _state_signal(view, chain, item, getter, setter, consumed)
    if local_value:
        from native.current_enabled_local_value import _read_local_enabled
        aliases['local_enabled_evidence'] = _read_local_enabled(view, chain, item, getters, getter, consumed)
    return {'public_enabled_rows': rows, 'method_table': table, 'getter': getter, 'setter': setter,
            'setter_state': setter_state,
            'getter_direct_field': consumed, 'setter_direct_field': assigned,
            'getter_index_evidence': dict(GETTER_STORAGE_EVIDENCE), **aliases}


@dataclass(frozen=True, eq=False)
class _CurrentLocalEnabled:
    """Private same-packet proof issued by the live lookup, outside the report."""

    session: object
    reads: object
    packet_id: int
    candidate: dict
    focus: tuple
    field_key: tuple
    raw: bytes


def read_current_enabled_contract(io, *, candidate, state_signal=False, local_value=False,
                                  full_menu=False, _local_proof_sink=None):
    if type(state_signal) is not bool:
        _fail('state_signal_option_invalid')
    if type(local_value) is not bool:
        _fail('local_enabled_option_invalid')
    if (type(full_menu) is not bool or full_menu and (not local_value or state_signal) or
            _local_proof_sink is not None and (not full_menu or not callable(_local_proof_sink))):
        _fail('full_menu_option_invalid')
    session, phase = io.session, io.phase
    packet_id, base = session.packet_id, session.module_base

    def current():
        if (type(packet_id) is not int or packet_id <= 0 or session is not io.session or
                session.packet_id != packet_id or session.module_base != base or session.build_id != BUILD_ID
                or phase != 'current_enabled_contract' or io.phase != phase):
            _fail('open_same_uncached_packet_required')

    def read(*key):
        current()
        value = io.read(*key)
        current()
        return value

    current()
    batch_recheck = (getattr(io, 'batch_heap_recheck', None) if _local_proof_sink is not None else None)
    namespace_io = io if _local_proof_sink is not None and type(io) is ModuleWatchReads else None
    view = _EnabledReads(read, io.module_read, base, current=current, batch_recheck=batch_recheck,
                         namespace_io=namespace_io)
    adapter = SimpleNamespace(read=view.read, session=session, phase=phase,
        limits=SimpleNamespace(max_depth=32, max_nodes=64, max_children=256))
    details, chain = candidate['details'], candidate['chain']
    scope, root = details['focus_input_scope'], candidate['root']
    focus = details['named_focus']['current_focus']
    class_name = focus['class']['qualified_name']
    full_agreement = (details.get('menu_state') in FULL_MENU_SCOPES and
                      details.get('menu', {}).get('status') == details.get('menu_state') and
                      details.get('named_and_content_focus_agree') is True and
                      'diagnostic_origin' not in details)
    if (candidate['root_class'] != 'MainMenuApp' or class_name not in LEAF_CLASSES or
            candidate['target_mask_and_gate_pass'] is not True or candidate['product_eligible'] is not False or
            (not full_agreement if full_menu else details.get('diagnostic_origin') != 'current_named_focus') or
            _local_proof_sink is not None and details.get('menu_state') not in PLAIN_MENU_SCOPES or
            scope['state'] != 'pending_caller_packet_validation' or
            scope['all_helper_callback_dependencies_rechecked'] is not True or
            details['input_route']['chain'] != chain or
            _same_item(root) != _same_item(scope['root']) or _same_item(root) != _same_item(focus['root']) or
            _same_item(focus) != _same_item(scope['current_focus'])):
        _fail('registered_current_focus_disagrees')
    actual = RegisteredResourceChain(adapter, base, []).chain(
        _number(chain['resource']), _number(chain['resource_owner_slot']), _number(chain['manager']))
    if actual != chain:
        _fail('registered_owner_chain_disagrees')
    _current_leaf(view, scope, _same_item(focus), class_name)
    graph = HelpPacket(None, adapter, base)
    leaf = graph.instance(*_same_item(focus)[:2], expected=focus, wanted_class=class_name)
    ancestor = graph.instance(*_same_item(root)[:2], expected=root, wanted_class='MainMenuApp')
    graph.ascend(leaf['display'], ancestor['display'])
    for item in (leaf, ancestor):
        if view.q(item['display']+0x20, item['as3']+0x88, item['display'], 0xe8) != _number(chain['script_root']):
            _fail('registered_script_root_disagrees')
    options = {}
    if state_signal:
        options['state_signal'] = True
    if local_value:
        options['local_value'] = True
    observed = _collect(view, focus, **options)
    view.finish()
    current()
    if _local_proof_sink is not None:
        local = observed['local_enabled_evidence']
        field = local['current_field']
        key = (_number(field['address']), field['size'], _number(field['owner_slot']),
               _number(field['expected_owner']), field['span'])
        raw = view.dependencies.get(key)
        if (any(type(value) is not int for value in key) or
                type(raw) is not bytes or raw not in (b'\0', b'\1') or
                local['local_enabled'] is not (raw == b'\1')):
            _fail('local_boolean_read_not_owned_by_packet')
        _local_proof_sink(_CurrentLocalEnabled(session, io, packet_id, candidate,
            (*_same_item(focus), class_name), key, raw))
    return {'kind': 'current_enabled_contract_research', 'build_id': BUILD_ID,
            'native_packet_id': packet_id, 'state': 'pending_caller_packet_validation',
            'focus_item': deepcopy(focus), **observed, 'additional_read_count': view.count,
            'all_helper_callback_dependencies_rechecked': True, 'enabled': None, 'activation_available': None,
            'property_lookup_verified': False, 'actual_invocation_verified': False, 'product_eligible': False}
