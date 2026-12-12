"""Read-only alpha frontier for one verified build, with an injected byte reader.

The callback receives a request dict; this module never opens a process or calls
game code. ``anchored`` requests fit the existing forward owner-span contract.
``module_rva`` requests require an independently verified module reader. They
must not be disguised as heap reads with an invented owner.

The current collector cannot prove ownership of the page header below a render
entry. For non-null entries, stop before that read and return an explicit plan.
No result proves rendered visibility, modal state, frame coherence or lifetime.
Static derivation: runtime/plans/menu-current-lifetime/popup-alpha/.
"""
from __future__ import annotations

import math
import struct
from typing import Callable

from native.as3_catalog import BUILD_ID, IMAGE_SIZE

DISPLAY_VTABLE_RVAS = frozenset((0x4def008, 0x5800b60, 0x4df22b0))
ALPHA_BINDING_RVA = 0x5f1a940
ALPHA_NATIVE_RVA = 0x470530
DEFAULT_TRANSFORM_RVA = 0x5e66ca0


def _address(value: int, *, allow_zero=False) -> int:
    if type(value) is not int or value < (0 if allow_zero else 1) or value >= 2**64:
        raise ValueError('invalid_address')
    return value


def parse_color_transform(raw: bytes) -> dict:
    """Interpret exactly 8 stored floats, without assigning them to any object."""
    if not isinstance(raw, bytes) or len(raw) != 32:
        raise ValueError('color_transform_requires_32_bytes')
    values = struct.unpack('<8f', raw)
    finite = [math.isfinite(value) for value in values]
    alpha = values[3]
    alpha_finite = finite[3]
    in_unit_interval = alpha_finite and 0 <= alpha <= 1
    # Native getter multiplies in float32; its AS3 wrapper divides in float64.
    getter_value = struct.unpack('<f', struct.pack('<f', alpha * 100))[0] / 100 if in_unit_interval else None
    return {'bytes_hex': raw.hex(), 'float_values': [value if ok else None for value, ok in zip(values, finite)],
            'finite_fields': finite, 'all_finite': all(finite), 'alpha_field_offset': '0xc',
            'alpha_multiplier': alpha if alpha_finite else None, 'alpha_finite': alpha_finite,
            'alpha_in_unit_interval': in_unit_interval, 'as3_getter_value_candidate': getter_value,
            'matches_static_default': values == (1., 1., 1., 1., 0., 0., 0., 0.),
            'product_eligible': False, 'visible_in_game': None, 'modal_active': None}


def render_entry_layout(entry: int) -> dict:
    """Compute a candidate index from the current EXE's 0x2984a0 arithmetic.

    The hard read frontier also requires a whole 0x48-byte stride to fit the
    page. This is a conservative bound, not proof of the allocator's slot count.
    """
    _address(entry)
    page = entry & ~0xfff
    offset = entry - page
    relative = offset - 0x30
    aligned = relative >= 0 and relative % 0x48 == 0
    fits = offset + 0x48 <= 0x1000
    index = relative // 0x48 if aligned else None
    return {'entry': hex(entry), 'page': hex(page), 'offset_in_page': hex(offset),
            'stride': '0x48', 'first_entry_offset': '0x30', 'aligned_to_candidate_stride': aligned,
            'full_stride_within_page': fits, 'index': index,
            'index_status': 'candidate_only' if aligned and fits else 'unsupported_entry_layout',
            'allocator_slot_count': None, 'page_owner_verified': False,
            'table': None, 'selected_state': None, 'alpha': None}


def probe_display_alpha(read: Callable[[dict], bytes], *, build_id: str, module_base: int,
                        display: int, display_owner_slot: int, expected_vtable_rva: int) -> dict:
    """Read supported endpoints and stop before any unproved derived-page read.

    Readers must validate the game's exact identity and the current packet. A
    callback failure is diagnostic; this function never retries without owners
    and never substitutes on-disk defaults for missing runtime bytes.
    """
    result = {'schema': 1, 'source': 'native_research', 'kind': 'display_alpha_frontier',
              'build_id': build_id, 'status': 'unverified', 'product_eligible': False,
              'runtime_semantics': None, 'atomic_snapshot': False, 'object_lifetime': 'unproven',
              'endpoint_consistent': False, 'visible_in_game': None, 'modal_active': None,
              'parent_alpha_accumulated': False, 'alpha': None, 'requests': [], 'diagnostics': [],
              'getter_binding': None, 'default_transform': None, 'render_entry': None,
              'blocked_read_plan': []}

    def request(kind, address, size, *, owner_slot=None, owner=None, span=None, rva=None):
        _address(address)
        if type(size) is not int or not 1 <= size <= 4096 or address + size >= 2**64:
            raise ValueError('invalid_read_range')
        item = {'kind': kind, 'address': address, 'size': size}
        if kind == 'anchored':
            _address(owner_slot); _address(owner)
            if type(span) is not int or not 1 <= span <= 1048576 or address < owner or address - owner + size > span:
                raise ValueError('forward_owner_span_required')
            item.update({'owner_slot': owner_slot, 'expected_owner': owner, 'span': span})
        else:
            if rva is None or rva < 0 or rva + size > IMAGE_SIZE:
                raise ValueError('module_range_invalid')
            item.update({'rva': rva, 'build_id': build_id, 'module_base': module_base})
        log = {**item, 'status': 'attempt'}
        result['requests'].append(log)
        try:
            raw = read(dict(item))
            if not isinstance(raw, bytes) or len(raw) != size:
                raise ValueError('short_or_nonbytes_read')
        except Exception as error:
            log.update({'status': 'failed', 'error': str(error), 'error_type': type(error).__name__})
            raise
        log.update({'status': 'completed', 'bytes_hex': raw.hex()})
        return raw

    def anchored(address, size, slot, owner, span):
        return request('anchored', address, size, owner_slot=slot, owner=owner, span=span)

    def module(rva, size):
        return request('module_rva', module_base + rva, size, rva=rva)

    try:
        if build_id != BUILD_ID:
            raise ValueError('unsupported_build')
        _address(module_base); _address(display); _address(display_owner_slot)
        if module_base + IMAGE_SIZE >= 2**64 or module_base & 0xffff or display & 7 or display_owner_slot & 7:
            raise ValueError('invalid_base_or_display_alignment')
        if type(expected_vtable_rva) is not int or expected_vtable_rva not in DISPLAY_VTABLE_RVAS:
            raise ValueError('unsupported_display_vtable')
        result.update({'display': hex(display), 'display_owner_slot': hex(display_owner_slot),
                       'module_base': hex(module_base), 'expected_vtable_rva': hex(expected_vtable_rva)})
        header = anchored(display, 8, display_owner_slot, display, 0x50)
        if struct.unpack('<Q', header)[0] != module_base + expected_vtable_rva:
            raise ValueError('display_vtable_mismatch')
        node_bytes = anchored(display + 0x48, 8, display_owner_slot, display, 0x50)
        node = struct.unpack('<Q', node_bytes)[0]
        node_header = None
        if node:
            result['render_entry'] = render_entry_layout(node)
            if result['render_entry']['index_status'] == 'candidate_only':
                node_header = anchored(node, 0x48, display + 0x48, node, 0x48)
                result['render_entry']['header_hex'] = node_header.hex()
            else:
                result['diagnostics'].append('render_entry_layout_not_supported')
        else:
            result['render_entry'] = {'entry': None, 'branch': 'null_uses_default_transform',
                                      'page': None, 'index': None, 'table': None, 'selected_state': None}

        binding = module(ALPHA_BINDING_RVA, 12)
        native, adjustment = struct.unpack('<Qi', binding)
        result['getter_binding'] = {'rva': hex(ALPHA_BINDING_RVA), 'target': hex(native),
                                    'this_adjustment': adjustment, 'verified': native == module_base + ALPHA_NATIVE_RVA and adjustment == 0}
        if not result['getter_binding']['verified']:
            raise ValueError('runtime_alpha_getter_binding_mismatch')
        default_raw = module(DEFAULT_TRANSFORM_RVA, 32)
        result['default_transform'] = parse_color_transform(default_raw)
        result['default_transform'].update({'source_rva': hex(DEFAULT_TRANSFORM_RVA),
                                            'applies_to_this_display': node == 0})

        if anchored(display, 8, display_owner_slot, display, 0x50) != header:
            raise ValueError('display_vtable_changed')
        if anchored(display + 0x48, 8, display_owner_slot, display, 0x50) != node_bytes:
            raise ValueError('render_entry_pointer_changed')
        if node_header is not None and anchored(node, 0x48, display + 0x48, node, 0x48) != node_header:
            raise ValueError('render_entry_header_changed')
        if module(ALPHA_BINDING_RVA, 12) != binding or module(DEFAULT_TRANSFORM_RVA, 32) != default_raw:
            raise ValueError('runtime_module_endpoint_changed')
        result['endpoint_consistent'] = True

        if node:
            result['status'] = ('blocked_missing_page_owner_anchor'
                                if result['render_entry']['index_status'] == 'candidate_only'
                                else 'blocked_unsupported_entry_layout')
            result['diagnostics'].append('current_reader_cannot_anchor_page_header_below_entry')
            layout = result['render_entry']
            result['blocked_read_plan'] = [
                {'step': 'page_header', 'address': hex((node & ~0xfff) + 0x20), 'size': 8,
                 'execute': False, 'requires': 'independently_verified_page_owner_pointer',
                 'reason': 'derived_page_owner_is_unproved_and_valid_entry_starts_after_page_header'},
                {'step': 'table_entry', 'address_formula': 'T + 0x28 + index * 8', 'size': 8,
                 'execute': False, 'requires': 'verified_T_from_page_header', 'candidate_index': layout['index']},
                {'step': 'color_transform', 'address_formula': 'selected_state + 0x50', 'size': 32,
                 'execute': False, 'requires': 'verified_selected_state_from_table_entry'}]
        else:
            color = result['default_transform']
            result['alpha'] = {key: color[key] for key in ('alpha_multiplier', 'alpha_finite', 'alpha_in_unit_interval', 'as3_getter_value_candidate')}
            result['alpha']['source'] = 'runtime_default_transform_null_entry_branch'
            result['status'] = 'default_branch_observed' if color['alpha_finite'] and color['alpha_in_unit_interval'] else 'default_alpha_outside_validated_range'
    except Exception as error:
        result.update({'status': 'read_or_validation_failed', 'alpha': None, 'endpoint_consistent': False,
                       'error': {'type': type(error).__name__, 'message': str(error)}})
    return result
