"""Read the ordinary declared public enabled property without invoking it.

The current enabled-contract helper supplies this view, its current receiver,
all getter bindings and the verified pure getter operand/field. This module
never opens a session or consumes a saved diagnostic as product authority.
"""
import hashlib
import struct

from native.as3_catalog import decode_slot_rows
from native.current_input_method_link import _same_item
from native.current_object_methods import _number
from native.focus_manager_domain import _ptr


_ABI_WINDOWS = {
    (0x388358, 298): '531a292c60bed3ea37b4dbfd496258d7ef2e4060fb19548e40792b4b4fe2bb3f',
    (0x3718a0, 134): '001ec2bd70427e3a49f1f6288b9838d3bbbce4a16bddaadbc90fefe2644d29b1',
    (0x371710, 315): '240304e00b921a9d760f87d23c17af760f0f9dd33705c6f9d96a479716597860',
    (0x3d3d70, 191): '905a0a7065a4a70f51b312ac47ea54202efdca88dcde1010531d041f788056f4',
    (0x3d5060, 31): 'e880ece01f06a2bf2e372a2774c205f85ee92844ae293d1280e34e0fa646429d',
    (0x3d5180, 57): '59e712f1c68962996c2ac74c13a83b1fa2d9bf81de70ee815f63d6e6046adf62',
    (0x38e60b, 28): '8619d382d2118bc985b3e30bb6e96d46c9b3a63789e54a6047cd066c2cb5c4f3',
    (0x36e1c8, 56): '7c72edc8c8c0baefcd44fdc4e0a04a19529888c808c1b7d0f11ef7801c700a63',
    (0x36e29d, 37): '318d55e6dd3ddfc9e71b9a889d49c640a0526877bcd5494909862bf3319e8f01',
    (0x36e402, 59): '97cec82aa0b22d02b8f89deb8225e265e0a4cbfe115e3885c4541db976e4df56',
    (0x36e4a3, 86): '098e91af28a47bd779eadf9d3c12287d78ac11e173b3a522390cf276d1740611',
    (0x3d53a0, 27): '16f2b42752c782e898d96a13b252534ffa98994b7424e63c4f176ab713dfd5e6',
    (0x3d5444, 18): '9231c246cb91ebe2faf798128f92352672920fea974d569b776b792a875568aa',
}
_MAX_HASH_MASK = 8191
_MAX_CHAIN = 64


def _fail(reason):
    raise ValueError('current_local_enabled_' + reason)


def _verify_abi(view):
    for key, expected in _ABI_WINDOWS.items():
        if hashlib.sha256(view.module(*key)).hexdigest() != expected:
            _fail('lookup_or_read_abi_disagrees')
    targets = struct.unpack('<14I', view.module(0x36e71c, 56))
    if (targets[4], targets[11], targets[13]) != (0x36e29d, 0x36e402, 0x36e402):
        _fail('read_dispatch_table_disagrees')


def _name_head(view, table_slot, table, name, name_owner):
    mask, = struct.unpack('<Q', view.read(table+8, 8, table_slot, table, 16))
    if mask > _MAX_HASH_MASK or (mask+1) & mask:
        _fail('name_table_bounds')
    name_hash, = struct.unpack('<I', view.read(name+0x1c, 4, name_owner, name, 40))
    bucket = index = name_hash & mask
    span = 16 + 24 * (mask+1)
    seen, entries = set(), []
    while 0 <= index <= mask and index not in seen and len(seen) < _MAX_CHAIN:
        seen.add(index)
        address = table + 16 + 24*index
        raw = view.read(address, 24, table_slot, table, span)
        next_index, node, slot_index = struct.unpack_from('<qQI', raw)
        if next_index == -2:
            _fail('name_not_in_trait_hash')
        _ptr(node, 'local_enabled_name_entry')
        candidate_hash, = struct.unpack('<I', view.read(node+0x1c, 4, address+8, node, 40))
        if candidate_hash & mask != bucket:
            _fail('name_table_foreign_bucket')
        entries.append({'index': index, 'raw_hex': raw.hex()})
        if node == name:
            return slot_index, {'table': hex(table), 'owner_slot': hex(table_slot), 'mask': mask,
                                'bucket': bucket, 'entries': entries}
        if next_index == -1:
            _fail('name_not_in_trait_hash')
        index = next_index
    _fail('name_table_chain_bounds_or_cycle')


def _slot_at(view, chain, index):
    groups = [group for group in chain if 0 <= index-group['base_index'] < group['count']]
    if len(groups) != 1:
        _fail('slot_index_outside_current_ancestry')
    group = groups[0]
    relative = index-group['base_index']
    address = group['rows'] + 64*relative
    raw = view.read(address, 64, group['address']+16, group['rows'], group['count']*64)
    row, = decode_slot_rows(raw, index)
    row.update(relative_index=relative, row_address=hex(address), slot_container=hex(group['address']),
               name_node=hex(row['name_node']), namespace_pointer=hex(row['namespace_pointer']))
    return row


def _selected_slot(view, chain, table_slot, table, name, name_owner, namespace):
    index, name_proof = _name_head(view, table_slot, table, name, name_owner)
    kind = namespace['kind_low4']
    # The two allowed callers supply either exact public or exact protected QName.
    if kind not in (0, 1):
        _fail('lookup_namespace_kind_unsupported')
    seen, rows = set(), []
    while index >= 0 and index not in seen and len(seen) < _MAX_CHAIN:
        seen.add(index)
        row = _slot_at(view, chain, index)
        if _number(row['name_node']) != name:
            _fail('slot_chain_wrong_name')
        address = _number(row['row_address'])
        candidate = view.namespace(_number(row['namespace_pointer']), address+24)
        rows.append({'row': row, 'namespace': candidate})
        # 0x371786..0x3717f9. Protected matches the kind alone; public
        # compares the URI StringNode pointer, not namespace object or text.
        if (candidate['kind_low4'] == kind and
                (kind == 1 or candidate['uri']['node'] == namespace['uri']['node'])):
            return row, {'name_lookup': name_proof, 'slot_chain': rows, 'selected_row_index': index}
        index = row['next_index']
    _fail('slot_chain_no_match_or_cycle')


def _same_row(row, expected):
    return all(row[key] == expected[key] for key in
               ('index', 'relative_index', 'row_address', 'slot_container', 'raw_hex'))


def _read_local_enabled(view, chain, item, getters, getter, consumed):
    if consumed is None:
        _fail('direct_getter_profile_required')
    s, owner, traits, _display = _same_item(item)
    category, = struct.unpack('<I', view.read(traits+0x90, 4, s+0x28, traits, 0xf0))
    if category in (0xb, 0x12, 0x13, 0x17):
        _fail('receiver_category_outside_ordinary_lookup')
    table_slot = traits+0x68
    table = _ptr(view.q(table_slot, s+0x28, traits, 0xf0), 'local_enabled_name_table')
    declaration = getter['dispatch']['declaration']
    file, file_owner = (_number(declaration[key]) for key in ('abc_file', 'abc_file_owner_slot'))
    vm = _ptr(view.q(file+0x28, file_owner, file, 0x148), 'local_enabled_vm')
    namespace = _ptr(view.q(vm+0x1d8, file+0x28, vm, 0x1e0), 'local_enabled_public_namespace')
    public = view.namespace(namespace, vm+0x1d8, '')
    if public['kind_low4'] != 0:
        _fail('public_namespace_not_default')
    _verify_abi(view)

    first = getters[0]
    name = _number(first['name_node'])
    public_row, public_proof = _selected_slot(view, chain, table_slot, table, name,
                                             _number(first['row_address']), public)
    if not any(_same_row(public_row, row) for row in getters):
        _fail('public_lookup_different_getter')
    qname, field = consumed['qname'], consumed['field']
    private = qname['namespace']
    if private['kind_low4'] != 1 or qname['runtime_identity_read'] is not True:
        _fail('protected_original_qname_required')
    interned = qname['interned_name']
    protected_row, protected_proof = _selected_slot(
        view, chain, table_slot, table, _number(interned['node']), _number(interned['owner_slot']), private)
    if not _same_row(protected_row, field['binding']) or protected_row['storage_kind'] != 5:
        _fail('protected_lookup_different_field')
    offset = protected_row['offset_or_index']
    if (field['address'], field['owner_slot'], field['expected_owner'], field['span'], field['size']) != (
            hex(s+offset), hex(owner), hex(s), offset+1, 1):
        _fail('boolean_field_owner_disagrees')
    raw = field['raw_hex']
    if raw not in ('00', '01') or consumed['raw_value'] is not (raw == '01'):
        _fail('noncanonical_boolean')
    return {'kind': 'current_declared_local_enabled_research', 'state': 'pending_caller_packet_validation',
            'lookup_scope': 'ordinary_single_qname_declared_slots', 'declared_slot_lookup_verified': True,
            'local_enabled': raw == '01', 'receiver_category': category,
            'public_namespace': public, 'public_lookup': public_proof, 'protected_lookup': protected_proof,
            'getter_method_id': getter['dispatch']['method_id'], 'getter_code_sha256': getter['original_body']['code_sha256'],
            'current_field': field, 'actual_invocation_verified': False, 'activation_available': None,
            'product_eligible': False}
