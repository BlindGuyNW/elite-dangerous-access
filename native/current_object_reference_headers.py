"""Bounded raw headers of current reference-wrapper fields; no target typing.

The current ControlOptionsPacket must already own the supplied item. A fresh
local packet rechecks its AS3/Traits/display bridge and current field catalog;
the existing field helper validates exact unique names, storage and row bytes.
Only nonnull, aligned, tag-zero reference_wrapper values authorize a 0xa0 read
from that actual field slot. No guessed owner, saved address, target method,
class/Array/Display interpretation, process access or VM invocation is used.

Every dependency, including each row, wrapper and full prefix, is compared
again inside one read/time budget. This requires an uncached callback phase.
The caller must still finish its full uncached recheck, owner/root validation,
native packet end and coordinator gates, and discard the entire diagnostic if
any fails. Pointer equality/rechecks are not an ABA or lifetime guarantee.
"""
from __future__ import annotations

import struct
import time
from types import SimpleNamespace

from native.as3_catalog import BUILD_ID
from native.control_options_probe import ControlOptionsPacket
from native.current_object_fields import _identity, read_current_object_fields
from native.focus_manager_domain import DomainReader, _ptr

PREFIX_SIZE = 0xa0


def _fail(reason):
    raise ValueError('current_reference_headers_' + reason)


def read_current_object_reference_headers(packet, item, names, *, max_reads=2000, max_seconds=3):
    """Return 1..4 raw owner-checked prefixes pending the outer packet gates.

    ``headers[name]`` contains the exact current field evidence, read tuple,
    prefix bytes and untyped Qwords. ``vtable_rva_candidate`` is subtraction
    only: this helper does not prove that Qword0 is a vtable in the main image.
    Qword+0x28 is not dereferenced or validated as Traits. Null/tagged references
    and unsupported field storage raise rather than return a partial result.
    """
    if (not isinstance(names, (list, tuple)) or not 1 <= len(names) <= 4 or
            any(not isinstance(name, str) or not 1 <= len(name) <= 256 or '\0' in name for name in names) or
            len(set(names)) != len(names)):
        _fail('names_invalid_or_duplicated')
    if not isinstance(packet, ControlOptionsPacket):
        _fail('current_options_packet_required')
    if getattr(packet.io, 'phase', None) == 'discovery':
        _fail('uncached_callback_phase_required')
    identity = _identity(item)
    registered = packet.instances.get(identity[0])
    if registered is None or _identity(registered) != identity:
        _fail('item_not_registered_in_current_packet')
    view = DomainReader(packet.io.read, packet.base, max_reads, max_seconds)
    fresh = ControlOptionsPacket(SimpleNamespace(read=view.read, limits=packet.io.limits), packet.base)
    try:
        current = fresh.instance(identity[0], identity[1], expected=item)
        fresh.class_name(current)
        fields = read_current_object_fields(fresh, current, names)
        headers = {}
        for name in names:
            field = fields['fields'][name]
            if field['storage'] != 'reference_wrapper' or field['size'] != 8:
                _fail('reference_wrapper_required:' + name)
            reference = struct.unpack('<Q', bytes.fromhex(field['raw_hex']))[0]
            if not reference or reference & 3:
                _fail('null_or_tagged_reference:' + name)
            _ptr(reference, 'reference_header_target')
            owner_slot = int(field['field_address'], 0)
            if (int(field['value'], 0) != reference or field['is_null'] is not False or
                    field['has_low_tag_bits'] is not False or field['low_tag_bits'] != 0 or
                    owner_slot != current['as3'] + int(field['offset'], 0)):
                _fail('wrapper_representation_mismatch:' + name)
            raw = view.read(reference, PREFIX_SIZE, owner_slot, reference, PREFIX_SIZE)
            first, at28 = struct.unpack_from('<Q', raw)[0], struct.unpack_from('<Q', raw, 0x28)[0]
            headers[name] = {'field': field, 'reference': hex(reference),
                'read_tuple': {'address': hex(reference), 'size': PREFIX_SIZE,
                    'owner_slot': hex(owner_slot), 'expected_owner': hex(reference), 'span': PREFIX_SIZE},
                'prefix_hex': raw.hex(), 'first_qword': hex(first),
                'vtable_rva_candidate': hex(first - packet.base) if first >= packet.base else None,
                'vtable_module_membership_verified': False, 'vtable_interpretation_verified': False,
                'offset_0x28_qword': hex(at28), 'traits_interpretation_verified': False,
                'traits_target_followed': False, 'qualified_class_name': None,
                'target_semantics': None, 'display_interpretation_verified': False,
                'array_interpretation_verified': False}
        view.finish()
    except (KeyError, TypeError, AttributeError, struct.error) as error:
        raise ValueError('current_reference_headers_current_evidence_shape_invalid') from error
    view.deadline()
    return {'schema': 1, 'kind': 'current_reference_wrapper_target_header_diagnostics',
        'build_id': BUILD_ID, 'source': 'native_research', 'item': fresh.describe(current),
        'requested_names': list(names), 'headers': headers,
        'state': 'pending_caller_packet_validation', 'pending': True, 'complete': False,
        'read_count': view.count, 'elapsed_seconds': time.monotonic() - view.started,
        'all_helper_callback_dependencies_rechecked': True,
        'caller_uncached_recheck_required': True, 'caller_current_owner_recheck_required': True,
        'caller_native_end_required': True, 'caller_coordinator_recheck_required': True,
        'property_lookup_verified': False, 'runtime_semantics': None, 'product_eligible': False,
        'global_focus_verified': False, 'modal_order_verified': False,
        'atomic_snapshot': False, 'aba_excluded': False, 'object_lifetime': 'unproven'}
