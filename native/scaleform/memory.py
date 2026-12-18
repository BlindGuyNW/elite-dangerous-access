"""Read-only Scaleform AS3 slot-offset, scalar, string, and reference RPM primitives."""
from __future__ import annotations

import math
import struct
from typing import Any

from elite_access.native_client import NativeReadError
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import PacketAnchorChanged
from native.scaleform.focus_format import _clean_text_token
from native.scaleform.labels import _short_class_name
from native.scaleform.models import UIReadAborted, UISessionCache


def _valid_ptr(value: int, label: str) -> int:
    if type(value) is not int or not 0 < value < (1 << 47) or value & 7:
        raise ValueError('registered_ui_invalid_' + label)
    return value


def _io_read_many(io, keys):
    read_many = getattr(io, 'read_many', None)
    if callable(read_many):
        return read_many(keys)
    return tuple(io.read(*key) for key in keys)


def _cached_class_name(graph: DiscoveryPacket, item: dict, cache: UISessionCache | None) -> str:
    traits = item['traits']
    if cache is not None:
        if traits in cache.class_names:
            return cache.class_names[traits]
        if traits in cache.unqualified_traits:
            raise ValueError('classname_traits_type_unverified')
    try:
        name = graph.class_name(item)
    except ValueError as exc:
        if cache is not None and type(exc) is ValueError and str(exc) == 'classname_traits_type_unverified':
            cache.unqualified_traits.add(traits)
        raise
    if cache is not None:
        cache.class_names[traits] = name
    return name


def _safe_short_class_name(
    graph: DiscoveryPacket,
    item: dict | None,
    cache: UISessionCache | None,
) -> str:
    """Resolve short AS3 class name fail-safely (built-in Flash Sprite/MovieClip traits raise ValueError)."""
    if item is None:
        return ''
    try:
        return _short_class_name(_cached_class_name(graph, item, cache))
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return ''


_DATA_SLOT_STORAGES = frozenset({
    'boolean', 'int32', 'uint32', 'number', 'string_node',
    'reference_wrapper', 'object_pointer', 'value_inline',
})


def _bulk_cache_catalog(traits: int, cat: dict, cache: UISessionCache) -> None:
    """Bulk-populate all data-slot offsets from a traits catalog into UISessionCache."""
    seen_pairs: set[tuple[str, str]] = set()
    for cont in cat.get('containers', ()):
        for slot in cont.get('slots', ()):
            sname = slot.get('name')
            storage = slot.get('storage')
            off = slot.get('offset_or_index')
            if not sname or storage not in _DATA_SLOT_STORAGES or type(off) is not int or not (0 <= off <= 65528):
                continue
            pair = (sname, storage)
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                cache.field_offsets[(traits, sname, storage)] = off
    cache.cataloged_traits.add(traits)


def _resolve_slot_offset(
    graph: DiscoveryPacket,
    item: dict,
    name: str,
    kind: str,
    cache: UISessionCache | None,
) -> int | None:
    """Resolve an AS3 data-slot byte offset, bulk-caching all data slots on first traits lookup."""
    traits = item['traits']
    key = (traits, name, kind)
    if cache is not None:
        if key in cache.field_offsets:
            return cache.field_offsets[key]
        if traits in cache.cataloged_traits:
            return None
    if not hasattr(graph, 'ensure_catalog'):
        return None
    try:
        cat = graph.ensure_catalog(traits, item['as3'])
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return None
    if cache is not None:
        _bulk_cache_catalog(traits, cat, cache)
        return cache.field_offsets.get(key)
    for cont in cat.get('containers', ()):
        for slot in cont.get('slots', ()):
            if slot.get('name') == name and slot.get('storage') == kind:
                off = slot.get('offset_or_index')
                if type(off) is int and 0 <= off <= 65528:
                    return off
                return None
    return None


def _read_field_fast(graph: DiscoveryPacket, item: dict, name: str, kind: str,
                     cache: UISessionCache | None) -> Any:
    """Read a typed AS3 primitive field, reusing bulk-cached slot offsets for this session."""
    io = getattr(graph, 'io', None)
    if io is not None and hasattr(graph, 'ensure_catalog'):
        off = _resolve_slot_offset(graph, item, name, kind, cache)
        if off is None:
            return None
        try:
            if kind == 'boolean':
                raw = io.read(item['as3'] + off, 1, item['owner_slot'], item['as3'], off + 1)
                if raw[0] not in (0, 1):
                    return None
                return raw[0] == 1
            if kind == 'int32':
                raw = io.read(item['as3'] + off, 4, item['owner_slot'], item['as3'], off + 4)
                return struct.unpack('<i', raw)[0]
            if kind == 'uint32':
                raw = io.read(item['as3'] + off, 4, item['owner_slot'], item['as3'], off + 4)
                return struct.unpack('<I', raw)[0]
            if kind == 'number':
                raw = io.read(item['as3'] + off, 8, item['owner_slot'], item['as3'], off + 8)
                val = struct.unpack('<d', raw)[0]
                return val if math.isfinite(val) else None
        except (NativeReadError, UIReadAborted, PacketAnchorChanged):
            raise
        except Exception:
            return None

    try:
        return graph.value(item, name, kind)
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return None


_FIELD_KIND_SIZES: dict[str, int] = {
    'boolean': 1,
    'int32': 4,
    'uint32': 4,
    'number': 8,
}


def _decode_scalar_field(kind: str, raw: bytes) -> Any:
    if kind == 'boolean':
        return (raw[0] == 1) if raw[0] in (0, 1) else None
    if kind == 'int32':
        return struct.unpack('<i', raw)[0]
    if kind == 'uint32':
        return struct.unpack('<I', raw)[0]
    if kind == 'number':
        val = struct.unpack('<d', raw)[0]
        return val if math.isfinite(val) else None
    return None


def _read_fields_fast(
    graph: DiscoveryPacket,
    item: dict,
    specs: tuple[tuple[str, str], ...],
    cache: UISessionCache | None,
) -> dict[str, Any]:
    """Read multiple primitive AS3 fields on one object in a single batched IPC."""
    io = getattr(graph, 'io', None)
    if (io is None
            or not hasattr(graph, 'ensure_catalog')
            or not callable(getattr(io, 'read_many', None))):
        return {name: _read_field_fast(graph, item, name, kind, cache) for name, kind in specs}
    results: dict[str, Any] = {name: None for name, _kind in specs}
    to_read: list[tuple[str, str, tuple[int, int, int, int, int]]] = []
    as3 = item['as3']
    owner_slot = item['owner_slot']
    for name, kind in specs:
        size = _FIELD_KIND_SIZES.get(kind)
        if size is None:
            continue
        off = _resolve_slot_offset(graph, item, name, kind, cache)
        if off is not None:
            to_read.append((name, kind, (as3 + off, size, owner_slot, as3, off + size)))
    if not to_read:
        return results
    try:
        raws = _io_read_many(io, tuple(entry[2] for entry in to_read))
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return {name: _read_field_fast(graph, item, name, kind, cache) for name, kind in specs}
    for (name, kind, _key), raw in zip(to_read, raws):
        try:
            results[name] = _decode_scalar_field(kind, raw)
        except Exception:
            results[name] = None
    return results


def _read_reference_fast(
    graph: DiscoveryPacket,
    item: dict,
    field_name: str,
    cache: UISessionCache | None,
    *,
    text: bool = False,
) -> dict | None:
    """Read a DisplayObject/TextField AS3 reference using bulk-cached reference_wrapper offsets."""
    io = getattr(graph, 'io', None)
    if io is not None and hasattr(graph, 'instance') and hasattr(graph, 'ensure_catalog'):
        off = _resolve_slot_offset(graph, item, field_name, 'reference_wrapper', cache)
        if off is None:
            return None
        try:
            s = item['as3']
            raw = io.read(s + off, 8, item['owner_slot'], s, off + 8)
            child = struct.unpack('<Q', raw)[0]
            if not child or child & 3:
                return None
            return graph.instance(child, s + off, text=text)
        except (NativeReadError, UIReadAborted, PacketAnchorChanged):
            raise
        except Exception:
            return None

    try:
        if text:
            return graph.reference(item, field_name, text=True)
        return graph.reference(item, field_name)
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except TypeError:
        try:
            return graph.reference(item, field_name)
        except (NativeReadError, UIReadAborted, PacketAnchorChanged):
            raise
        except Exception:
            return None
    except Exception:
        return None


def _display_node_with_name(
    graph: DiscoveryPacket,
    disp_addr: int,
    *,
    path: list[int],
) -> dict:
    """Return a walk-ready display node copy guaranteed to populate 'name'."""
    base_node = graph.nodes[disp_addr]
    if 'name' not in base_node:
        menu = getattr(graph, 'menu', None)
        menu_nodes = getattr(menu, 'nodes', None)
        if isinstance(menu_nodes, dict) and disp_addr in menu_nodes and 'name' in menu_nodes[disp_addr]:
            base_node['name'] = menu_nodes[disp_addr]['name']
        else:
            resolved_name: str | None = None
            io = getattr(graph, 'io', None)
            if io is not None and menu is not None and hasattr(menu, 'string'):
                try:
                    extra = struct.unpack(
                        '<Q', io.read(disp_addr + 0x70, 8, base_node['owner_slot'], disp_addr, 0xe8),
                    )[0]
                    if extra and not (extra & 7):
                        name_node = struct.unpack(
                            '<Q', io.read(extra + 0x10, 8, disp_addr + 0x70, extra, 0x18),
                        )[0]
                        resolved_name = menu.string(name_node, extra + 0x10)
                except (NativeReadError, UIReadAborted, PacketAnchorChanged):
                    raise
                except Exception:
                    resolved_name = None
            base_node['name'] = resolved_name
    return {**base_node, 'path': path}


_AS3_USER_LIMIT = 1 << 47
_AS3_DYNAMIC_OBJECT_VTABLE_RVA = 0x04ea6df0
_AS3_EMPTY_DYNAMIC_TABLE_RVA = 0x05f2cfb0


def _read_as3_string_node(io, node_ptr: int, owner_slot: int, *, max_bytes: int = 256) -> str | None:
    """Read one Scaleform ASStringNode (40-byte header: +0x00 chars*, +0x20 size)."""
    if not node_ptr or node_ptr & 7 or not (0 < node_ptr < _AS3_USER_LIMIT):
        return None
    try:
        header = io.read(node_ptr, 40, owner_slot, node_ptr, 40)
        chars_ptr = struct.unpack_from('<Q', header, 0)[0]
        size = struct.unpack_from('<I', header, 32)[0]
        if size == 0 or size > max_bytes or not chars_ptr or not (0 < chars_ptr < _AS3_USER_LIMIT):
            return None
        raw = io.read(chars_ptr, size, node_ptr, chars_ptr, size)
        return raw.decode('utf-8', errors='strict')
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return None


def _read_dynamic_object_strings(
    graph: DiscoveryPacket,
    item: dict | None,
    field_name: str,
    wanted_keys: tuple[str, ...],
    cache: UISessionCache | None,
) -> dict[str, str]:
    """Read named string properties from an AS3 Object slot's own dynamic hash table (e.g. Button._data)."""
    if item is None or not wanted_keys:
        return {}
    wanted = set(wanted_keys)
    io = getattr(graph, 'io', None)
    if io is None or not hasattr(graph, 'ensure_catalog'):
        vals = item.get('values') if isinstance(item, dict) else None
        raw_obj = vals.get(field_name) if isinstance(vals, dict) else None
        if isinstance(raw_obj, dict):
            out: dict[str, str] = {}
            for k in wanted_keys:
                v = raw_obj.get(k)
                if isinstance(v, str):
                    tok = _clean_text_token(v)
                    if tok:
                        out[k] = tok
            return out
        return {}

    module_base = getattr(graph, 'base', 0) or (cache.module_base if cache is not None else 0)
    if not module_base:
        return {}
    s = item['as3']
    obj_addr = 0
    obj_slot = 0
    for st_kind in ('value_inline', 'object_pointer', 'reference_wrapper'):
        off = _resolve_slot_offset(graph, item, field_name, st_kind, cache)
        if off is None:
            continue
        try:
            if st_kind == 'value_inline':
                raw = io.read(s + off, 32, item['owner_slot'], s, off + 32)
                flags = struct.unpack_from('<I', raw, 0)[0]
                if (flags & 0x1f) == 0x0c and not (flags & 0x200):
                    obj_addr = struct.unpack_from('<Q', raw, 16)[0]
                    obj_slot = s + off + 16
            else:
                raw = io.read(s + off, 8, item['owner_slot'], s, off + 8)
                cand = struct.unpack('<Q', raw)[0] & ~3
                if cand:
                    obj_addr = cand
                    obj_slot = s + off
        except (NativeReadError, UIReadAborted, PacketAnchorChanged):
            raise
        except Exception:
            continue
        if obj_addr:
            break
    if not obj_addr or obj_addr & 7 or not (0 < obj_addr < _AS3_USER_LIMIT):
        return {}

    try:
        obj_hdr = io.read(obj_addr, 0x38, obj_slot, obj_addr, 0x38)
        if struct.unpack_from('<Q', obj_hdr, 0)[0] != module_base + _AS3_DYNAMIC_OBJECT_VTABLE_RVA:
            return {}
        table = struct.unpack_from('<Q', obj_hdr, 0x30)[0]
        if not table or table & 7 or table == module_base + _AS3_EMPTY_DYNAMIC_TABLE_RVA:
            return {}
        thdr = io.read(table, 64, obj_addr + 0x30, table, 64)
        count = struct.unpack_from('<I', thdr, 8)[0]
        bitmap_end = struct.unpack_from('<Q', thdr, 16)[0]
        capacity = struct.unpack_from('<I', thdr, 24)[0]
        keys_ptr = struct.unpack_from('<Q', thdr, 32)[0]
        values_ptr = struct.unpack_from('<Q', thdr, 40)[0]
        if not (1 <= count <= capacity <= 64) or not keys_ptr or not values_ptr:
            return {}
        bitmap_size = ((capacity + 64) // 64) * 8
        if bitmap_end != table + 0x40 + bitmap_size:
            return {}
        bitmap_raw = io.read(table + 0x40, bitmap_size, obj_addr + 0x30, table, 0x40 + bitmap_size)
        bits = int.from_bytes(bitmap_raw, 'little')
        if bits >> capacity:
            return {}
        key_rows = io.read(keys_ptr, capacity * 16, table + 0x20, keys_ptr, capacity * 16)
        val_rows = io.read(values_ptr, capacity * 32, table + 0x28, values_ptr, capacity * 32)
        out = {}
        for entry in range(capacity):
            if not (bits & (1 << entry)):
                continue
            k_node = struct.unpack_from('<Q', key_rows, entry * 16 + 8)[0]
            k_str = _read_as3_string_node(io, k_node, keys_ptr + entry * 16 + 8, max_bytes=64)
            if k_str not in wanted:
                continue
            v_off = entry * 32
            v_flags = struct.unpack_from('<I', val_rows, v_off)[0]
            v_kind = v_flags & 0x1f
            if v_kind not in (0x0a, 5) or (v_flags & 0x200):
                continue
            v_node = struct.unpack_from('<Q', val_rows, v_off + 16)[0]
            v_str = _read_as3_string_node(io, v_node, values_ptr + v_off + 16, max_bytes=256)
            tok = _clean_text_token(v_str) if v_str else None
            if tok:
                out[k_str] = tok
            if len(out) == len(wanted):
                break
        return out
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return {}


def _read_string_field_fast(
    graph: DiscoveryPacket,
    item: dict,
    name: str,
    cache: UISessionCache | None,
    *,
    max_bytes: int = 256,
) -> str | None:
    """Read an AS3 string_node slot using bulk-cached slot offsets."""
    io = getattr(graph, 'io', None)
    if io is None or not hasattr(graph, 'ensure_catalog'):
        try:
            val = graph.value(item, name, 'string_node')
            return val if isinstance(val, str) and val.strip() else None
        except (NativeReadError, UIReadAborted, PacketAnchorChanged):
            raise
        except Exception:
            return None
    off = _resolve_slot_offset(graph, item, name, 'string_node', cache)
    if off is None:
        return None
    try:
        raw_ptr = io.read(item['as3'] + off, 8, item['owner_slot'], item['as3'], off + 8)
        node_ptr = struct.unpack('<Q', raw_ptr)[0]
        if not node_ptr:
            return None
        header = io.read(node_ptr, 40, item['as3'] + off, node_ptr, 40)
        str_ptr = struct.unpack_from('<Q', header, 0)[0]
        size = struct.unpack_from('<I', header, 32)[0]
        if size == 0 or size > max_bytes or not str_ptr:
            return None
        text = io.read(str_ptr, size, node_ptr, str_ptr, size).decode('utf-8', errors='strict')
        return text if text.strip() else None
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return None


def _read_number_field(graph: DiscoveryPacket, item: dict, name: str,
                       cache: UISessionCache | None) -> float | None:
    """Read an AS3 IEEE-754 double slot ('number') using bulk-cached slot offsets."""
    val = _read_field_fast(graph, item, name, 'number', cache)
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        return float(val)
    return None


def _read_plain_ref_ptr(
    graph: DiscoveryPacket,
    as3_ptr: int,
    owner_slot: int,
    traits: int,
    field_name: str,
    cache: UISessionCache | None,
) -> tuple[int, int] | None:
    """Read a reference_wrapper pointer (without requiring a DisplayObject) and return (ptr, slot_addr)."""
    io = getattr(graph, 'io', None)
    if io is None:
        return None
    off = _resolve_slot_offset(
        graph, {'as3': as3_ptr, 'owner_slot': owner_slot, 'traits': traits},
        field_name, 'reference_wrapper', cache,
    )
    if off is None:
        return None
    try:
        raw = io.read(as3_ptr + off, 8, owner_slot, as3_ptr, off + 8)
        ptr = struct.unpack('<Q', raw)[0] & ~3
        return (ptr, as3_ptr + off) if ptr else None
    except (NativeReadError, UIReadAborted, PacketAnchorChanged):
        raise
    except Exception:
        return None
