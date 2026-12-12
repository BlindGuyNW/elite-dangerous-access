"""Current generic AS3 reference research; no process, VM or display APIs.

For BUILD_ID only, ctor RVA 0x003e2780 calls 0x0037c060 and then installs
vptr 0x04df8910. The common constructor stores InstanceTraits at S+0x28
(0x0037c08c). This permits the shared name/slot-container readers without
the display-only I->S->D contract. It does NOT make this vptr a class ID:
several AS3 classes share it; custom Traits/name must be read separately.

The caller validates the parent field's current name/storage/metadata and
passes its owner path. All reads belong to that caller's current packet.
The caller must recheck the enclosing path and all reads, finish the native
packet, and discard this entire result on any failure. No result here is an
atomic snapshot, an ABA/lifetime proof or product accessibility semantics.
"""
from __future__ import annotations

import struct

from native.as3_catalog import BUILD_ID, Reader, catalog_slots, qualified_class_name


GENERIC_INSTANCE_VTABLE = 0x04ea6dd0
CUSTOM_TRAITS_VTABLE = 0x04eaa570
MAX_POINTER = 0x00007fffffffffff


def _pointer(value, reason, *, nullable=False):
    if type(value) is not int or value < 0 or value > MAX_POINTER or value & 7:
        raise ValueError(reason)
    if not nullable and not value:
        raise ValueError(reason)
    return value


def discover_object(read: Reader, *, build_id: str, module_base: int,
                    owner_slot: int, owner_read: tuple[int, int, int],
                    expected_reference: int | None = None,
                    expected_class: str | None = None, allow_null: bool = True,
                    max_depth: int = 16, max_slots: int = 1024,
                    instance_span: int = 4096, read_values: bool = False,
                    include_methods: bool = False) -> dict:
    """Discover one untagged generic instance through a current parent field.

    ``owner_read=(parent_owner_slot, parent_address, parent_span)`` supplies
    the existing five-argument reader's anchor for reading ``owner_slot``.
    It is required even when expected_reference is supplied, so a pointer
    copied from an earlier capture cannot replace the current parent read.
    Null is explicit unknown, not a class instance or a default focus.
    Only custom InstanceTraits supported by qualified_class_name are allowed.
    Builtin Array/Vector, display instances, tagged and weak references are
    deliberately outside this module's verified layout.
    """
    if build_id != BUILD_ID:
        raise ValueError('unsupported_build')
    _pointer(module_base, 'object_module_base_invalid')
    _pointer(owner_slot, 'object_owner_slot_invalid')
    if (not isinstance(owner_read, (tuple, list)) or len(owner_read) != 3 or
            type(owner_read[2]) is not int or not 8 <= owner_read[2] <= 1048576):
        raise ValueError('object_parent_owner_path_invalid')
    parent_slot, parent, parent_span = owner_read
    _pointer(parent_slot, 'object_parent_owner_path_invalid')
    _pointer(parent, 'object_parent_owner_path_invalid')
    if not parent <= owner_slot < owner_slot + 8 <= parent + parent_span <= MAX_POINTER:
        raise ValueError('object_field_outside_current_parent')
    if expected_reference is not None:
        _pointer(expected_reference, 'object_expected_reference_not_strong', nullable=True)
    if expected_class is not None and (not isinstance(expected_class, str) or not expected_class or
                                       '\0' in expected_class):
        raise ValueError('object_expected_class_invalid')
    if (type(max_depth) is not int or not 1 <= max_depth <= 16 or
            type(max_slots) is not int or not 1 <= max_slots <= 1024 or
            type(instance_span) is not int or not 144 <= instance_span <= 65536 or
            any(type(value) is not bool for value in (allow_null, read_values, include_methods))):
        raise ValueError('object_limits_invalid')

    def block(address, size, slot, owner, span):
        if any(type(value) is not int or not 0 < value <= MAX_POINTER for value in (slot, owner)):
            raise ValueError('object_read_anchor_invalid')
        if (type(address) is not int or type(size) is not int or type(span) is not int or
                not 1 <= size <= 4096 or not owner <= address < address + size <= owner + span <= MAX_POINTER):
            raise ValueError('object_read_outside_owner')
        value = read(address, size, slot, owner, span)
        if not isinstance(value, bytes) or len(value) != size:
            raise ValueError('object_short_read')
        return value

    def reference():
        return struct.unpack('<Q', block(owner_slot, 8, parent_slot, parent, parent_span))[0]

    current = reference()
    _pointer(current, 'object_reference_not_strong', nullable=True)
    if expected_reference is not None and current != expected_reference:
        raise ValueError('object_reference_changed')
    result = {'schema': 1, 'kind': 'as3_object_reference_research', 'build_id': build_id,
              'state': 'null' if current == 0 else 'object', 'as3': current,
              'owner_slot': owner_slot, 'owner_read': list(owner_read),
              'traits': None, 'class': None, 'catalog': None, 'product_eligible': False,
              'runtime_semantics': None, 'object_lifetime': 'unproven',
              'atomic_snapshot': False, 'aba_excluded': False,
              'packet_validation': 'caller_required', 'parent_binding_validation': 'caller_required'}
    if current == 0:
        if not allow_null:
            raise ValueError('object_reference_null')
        if reference() != 0:
            raise ValueError('object_reference_changed')
        result['unknown_reason'] = 'current_reference_is_null'
        return result

    vtable = block(current, 8, owner_slot, current, instance_span)
    if struct.unpack('<Q', vtable)[0] != module_base + GENERIC_INSTANCE_VTABLE:
        raise ValueError('object_instance_type_unverified')
    trait_raw = block(current + 0x28, 8, owner_slot, current, instance_span)
    traits = _pointer(struct.unpack('<Q', trait_raw)[0], 'object_traits_not_strong')
    traits_vtable = block(traits, 8, current + 0x28, traits, 0xe8)
    if struct.unpack('<Q', traits_vtable)[0] != module_base + CUSTOM_TRAITS_VTABLE:
        raise ValueError('object_traits_type_unverified')
    name = qualified_class_name(block, build_id=build_id, module_base=module_base,
                                traits=traits, traits_owner_slot=current + 0x28)
    if expected_class is not None and name['qualified_name'] != expected_class:
        raise ValueError('object_class_mismatch')
    catalog = catalog_slots(block, build_id=build_id, instance=current,
                            instance_owner_slot=owner_slot, traits=traits,
                            max_depth=max_depth, max_slots=max_slots,
                            instance_span=instance_span, read_values=read_values,
                            include_methods=include_methods)
    # Consumers choose data fields by name/storage. Do not silently resolve an
    # override or namespace collision; such a class needs a separate contract.
    names = set()
    for container in catalog['containers']:
        for row in container['slots']:
            if row['storage_kind'] >= 11:
                continue
            field_name = row.get('name')
            if not isinstance(field_name, str) or not field_name or '\0' in field_name:
                raise ValueError('object_field_name_unverified')
            if field_name in names:
                raise ValueError('object_field_name_ambiguous')
            names.add(field_name)
            if row.get('storage') == 'unknown' or not 1 <= row['storage_kind'] <= 10:
                raise ValueError('object_field_storage_unverified')
    if (block(current, 8, owner_slot, current, instance_span) != vtable or
            block(current + 0x28, 8, owner_slot, current, instance_span) != trait_raw or
            block(traits, 8, current + 0x28, traits, 0xe8) != traits_vtable or
            reference() != current):
        raise ValueError('object_owner_or_traits_changed')
    result.update(traits=traits, **{'class': name}, catalog=catalog,
                  instance_vtable_rva=GENERIC_INSTANCE_VTABLE,
                  traits_vtable_rva=CUSTOM_TRAITS_VTABLE)
    return result


def field_binding(result: dict, name: str, storage: str) -> dict:
    """Select one current catalog row; never guess an inherited field offset."""
    if (result.get('state') != 'object' or result.get('build_id') != BUILD_ID or
            not result.get('catalog')):
        raise ValueError('object_catalog_absent')
    matches = [row for container in result['catalog']['containers'] for row in container['slots']
               if row.get('name') == name]
    if len(matches) != 1:
        raise ValueError('object_field_binding_ambiguous_or_absent')
    row = matches[0]
    if row.get('storage') != storage or row['storage_kind'] >= 11:
        raise ValueError('object_field_binding_storage_mismatch')
    return dict(row)
