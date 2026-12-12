"""Pending raw fields from an item already registered in this options packet.

The caller supplies the current ControlOptionsPacket, its current item (or its
description), and 1..12 exact field names. No heap address, offset, storage, read
callback, process or CLI is accepted separately. Names must be unique throughout
the packet's current inherited data-slot catalog, and ``packet.binding`` verifies
the exact current row/storage before a value is read with the registered owner
slot. Method/getter names omitted by that catalog are not a VM property lookup.

Reference wrappers remain raw 64-bit values: low bits are diagnostic, null is
only raw zero, and no target is followed or assigned a type/display relationship.
All returned values are provisional. The caller MUST discard this whole result
if its uncached dependency/owner recheck, native packet end or coordinator check
fails. A successful return does not perform any of those acceptance steps and
does not establish expansion, availability, focus, lifetime or product semantics.
"""
from __future__ import annotations

import math
import struct

from native.as3_catalog import BUILD_ID


MAX_FIELDS = 12
FIELD_SIZES = {'boolean': 1, 'int32': 4, 'number': 8, 'reference_wrapper': 8}
_IDENTITY = ('as3', 'owner_slot', 'traits', 'display')


def _fail(reason):
    raise ValueError('current_object_fields_' + reason)


def _address(value):
    if type(value) is int:
        address = value
    elif isinstance(value, str):
        try:
            address = int(value, 0)
        except ValueError:
            _fail('item_identity_invalid')
    else:
        _fail('item_identity_invalid')
    if not 0 < address < 2**64 or address & 7:
        _fail('item_identity_invalid')
    return address


def _identity(item):
    if not isinstance(item, dict):
        _fail('item_identity_invalid')
    try:
        return tuple(_address(item[key]) for key in _IDENTITY)
    except KeyError:
        _fail('item_identity_invalid')


def read_current_object_fields(packet, item, names):
    """Read pending raw data values; acceptance remains with the outer packet.

    ``fields[name]`` contains exact storage, metadata row, raw bytes and the
    actual owner-slot/span read tuple. Primitive ``value`` is bool/int/finite
    double; a reference ``value`` is the unchanged hexadecimal Qword string.
    No reference value is an authorized address for a subsequent read.
    """
    if (not isinstance(names, (list, tuple)) or not 1 <= len(names) <= MAX_FIELDS or
            any(not isinstance(name, str) or not name or len(name) > 256 or '\0' in name
                for name in names)):
        _fail('names_invalid')
    if len(set(names)) != len(names):
        _fail('requested_names_duplicated')
    identity = _identity(item)
    registered = packet.instances.get(identity[0])
    if registered is None or _identity(registered) != identity:
        _fail('item_not_registered_in_current_packet')
    s, owner_slot, traits, _display = identity
    catalog = packet.ensure_catalog(traits, s)
    if catalog.get('build_id') != BUILD_ID or _address(catalog.get('traits')) != traits:
        _fail('catalog_identity_or_build_invalid')
    # The existing catalog covers the actual whole ancestry, not only the leaf
    # class. Ambiguity is rejected even if namespaces or storage kinds differ.
    rows = [row for container in catalog['containers'] for row in container['slots']]
    selected = []
    for name in names:
        matches = [row for row in rows if row.get('name') == name]
        if len(matches) != 1:
            _fail('name_ambiguous_or_missing:' + name)
        row = matches[0]
        storage = row.get('storage')
        if storage not in FIELD_SIZES:
            _fail('unsupported_storage:' + name)
        selected.append((name, storage, row))

    fields = {}
    for name, storage, row in selected:
        offset = packet.binding(traits, s, name, storage)
        size = FIELD_SIZES[storage]
        if (type(offset) is not int or offset != row.get('offset_or_index') or
                not 0x90 <= offset <= 65528 or offset + size > 65536 or
                s + offset + size >= 2**64):
            _fail('binding_range_invalid:' + name)
        raw = packet.io.read(s + offset, size, owner_slot, s, offset + size)
        if not isinstance(raw, bytes) or len(raw) != size:
            _fail('field_short_or_invalid_read:' + name)
        extra = {}
        if storage == 'boolean':
            if raw[0] not in (0, 1):
                _fail('noncanonical_boolean:' + name)
            value = bool(raw[0])
        elif storage == 'int32':
            value = struct.unpack('<i', raw)[0]
        elif storage == 'number':
            value = struct.unpack('<d', raw)[0]
            if not math.isfinite(value):
                _fail('nonfinite_number:' + name)
        else:
            reference = struct.unpack('<Q', raw)[0]
            value = hex(reference)
            extra = {'is_null': reference == 0, 'low_tag_bits': reference & 3,
                     'has_low_tag_bits': bool(reference & 3),
                     'reference_target_followed': False,
                     'reference_tag_semantics': None,
                     'reference_target_type': None, 'reference_target_display': None}
        fields[name] = {
            'name': name, 'storage': storage, 'offset': hex(offset),
            'row_address': row['row_address'], 'row_raw_hex': row['raw_hex'],
            'namespace_pointer': row['namespace_pointer'],
            'field_address': hex(s + offset), 'owner_slot': hex(owner_slot),
            'expected_owner': hex(s), 'span': offset + size, 'size': size,
            'raw_hex': raw.hex(), 'value': value, **extra,
        }
    return {
        'kind': 'current_object_field_diagnostics', 'build_id': BUILD_ID,
        'source': 'native_research', 'item': packet.describe(registered),
        'requested_names': list(names), 'fields': fields,
        'pending': True, 'complete': False,
        'scope': 'current_inherited_data_slot_raw_values_only',
        'property_lookup_verified': False, 'runtime_semantics': None,
        'expanded': None, 'activation_available': None, 'product_eligible': False,
        'atomic_snapshot': False, 'aba_excluded': False,
        'generation': None, 'object_lifetime': 'unproven',
        'caller_uncached_recheck_required': True,
        'caller_current_owner_recheck_required': True,
        'caller_native_end_required': True,
        'caller_coordinator_recheck_required': True,
    }
