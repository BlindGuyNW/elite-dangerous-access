"""Pure read-only ReadProcessMemory bridge for Elite Dangerous C++ DataStore.

Reads Frontier's unified native C++ ``DataStore`` singleton directly from
``EliteDangerous64.exe`` process memory without scanning Scaleform SWF trees or
waiting on disk Journal / Outfitting.json writes.

Verified layout on ``EliteDangerous64.exe`` (build ``ed5a8f8c...``):
- 1-hop ``.data`` anchor: ``slab = *(u64*)(module_base + 0x5F76A10)``,
  ``real_ds = slab + 0xD8``, verified by ``*(u64*)(real_ds) == module_base + 0x55DC218``.
- Fallback anchor: ``scan_vtable(0x55DC218)`` returning the unique heap singleton.
- Header at ``real_ds``:
  - ``+0x18``: ``uint64_t capacity`` (16384)
  - ``+0x28``: ``DataStoreNode* nodes`` (flat array of 48-byte nodes, 768 KB)
  - ``+0x30``: ``uint32_t root_idx`` (0)
  - ``+0x108``: ``StringTable`` (``+0x10 stride=16``, ``+0x18 buf_start``,
    ``+0x28 buf_cap``, ``+0x30 st_base`` reverse-growing, ``+0x42 uint16 count``).
- 48-byte ``DataStoreNode``:
  - ``+0x00``: ``parent_idx``, ``first_child_idx``, ``next_sibling_idx``, ``prev_sibling_idx`` (4 x u32)
  - ``+0x10``: ``symbol_id`` (u16), ``node_type`` (u8: 0=Context, 1=Property), ``generation`` (u8)
  - ``+0x18``: ``ValueObject* val_ptr`` (u64)
  - ``+0x20``: ``has_val`` (u8, non-zero on live Property nodes)

Zero writes, zero injection, zero OCR; fail-closed on unknown builds or races.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import struct
import time
from typing import Any

from elite_access.native_client import NativeReadError
from native.menu_watch_probe import PacketAnchorChanged

_USER_ADDR_MIN = 0x10000
_USER_ADDR_MAX = 1 << 47
_NONE_IDX = 0xFFFFFFFF
_NODE_SIZE = 48
_MAX_NODES_CAP = 65536
_MAX_CONTAINER_DEPTH = 3
_MAX_LIST_ITEMS = 128
_MAX_REACTIVE_BUCKETS = 256
_MAX_REACTIVE_ITEMS = 128


@dataclass(frozen=True)
class DataStoreBuildProfile:
    pool_slab_rva: int
    slab_instance_offset: int
    vtable_rva: int
    vt_bool: int
    vt_i32: int
    vt_u32: int
    vt_i64: int
    vt_u64: int
    vt_f32: int
    vt_str: int
    vt_reactive: int
    vt_list: int


KNOWN_DATASTORE_PROFILES_BY_BUILD: dict[str, DataStoreBuildProfile] = {
    'ed5a8f8cd10f9a80d3bda5badd7ba1d4fcfc15996c8c7e018852cb170e264b63': DataStoreBuildProfile(
        pool_slab_rva=0x5F76A10,
        slab_instance_offset=0xD8,
        vtable_rva=0x55DC218,
        vt_bool=0x51141B0,
        vt_i32=0x5114090,
        vt_u32=0x5114120,
        vt_i64=0x5115278,
        vt_u64=0x51151C0,
        vt_f32=0x5113F70,
        vt_str=0x5113E38,
        vt_reactive=0x5114478,
        vt_list=0x5114360,
    ),
    'acfbf3b2e497bb93390756dbb8c8e763982a22b14e790574a0f249bb1cbb18fd': DataStoreBuildProfile(
        pool_slab_rva=0x603CB10,
        slab_instance_offset=0xD8,
        vtable_rva=0x56947C8,
        vt_bool=0x51C2E90,
        vt_i32=0x51C2D70,
        vt_u32=0x51C2E00,
        vt_i64=0x51C3F58,
        vt_u64=0x51C3EA0,
        vt_f32=0x51C2C50,
        vt_str=0x51C2B18,
        vt_reactive=0x51C3158,
        vt_list=0x51C3040,
    ),
    'ab682e9ac14c595729e260b7ee952b396672b0865a4a841f6782c51ed26d229e': DataStoreBuildProfile(
        pool_slab_rva=0x603CB10,
        slab_instance_offset=0xD8,
        vtable_rva=0x5694A28,
        vt_bool=0x51C2E90,
        vt_i32=0x51C2D70,
        vt_u32=0x51C2E00,
        vt_i64=0x51C3F58,
        vt_u64=0x51C3EA0,
        vt_f32=0x51C2C50,
        vt_str=0x51C2B18,
        vt_reactive=0x51C3158,
        vt_list=0x51C3040,
    ),
    'b1e9c86ca6c3d7ea693cc86972562cedd6251702b19d1e1565b37108378ae8ae': DataStoreBuildProfile(
        pool_slab_rva=0x603CB20,
        slab_instance_offset=0xD8,
        vtable_rva=0x5694B08,
        vt_bool=0x51C2EB0,
        vt_i32=0x51C2D90,
        vt_u32=0x51C2E20,
        vt_i64=0x51C3F78,
        vt_u64=0x51C3EC0,
        vt_f32=0x51C2C70,
        vt_str=0x51C2B38,
        vt_reactive=0x51C3178,
        vt_list=0x51C3060,
    ),
}


@dataclass(frozen=True)
class DataStoreHeader:
    build_id: str
    pid: int
    creation: str
    module_base: int
    real_ds: int
    slab_base: int
    nodes_ptr: int
    capacity: int
    total_nodes_bytes: int
    root_idx: int
    st_stride: int
    st_start: int
    st_cap_bytes: int
    st_base: int
    st_count: int


def _is_plausible_user_ptr(addr: int) -> bool:
    return type(addr) is int and _USER_ADDR_MIN <= addr < _USER_ADDR_MAX and (addr & 7) == 0


def _packet_invalidated(session) -> bool:
    return hasattr(session, 'packet_id') and getattr(session, 'packet_id', None) is None


def _read_chunked(
    session,
    base_addr: int,
    total_bytes: int,
    owner_slot: int,
    expected_owner: int,
    span: int,
) -> bytes:
    """Read a contiguous owned range using the largest safe batch/chunk sizes."""
    max_chunk = min(int(getattr(session, 'effective_max_read_size', 4096)), 65536)
    max_batch_bytes = int(getattr(session, 'effective_max_batch_bytes', 32768))
    max_batch_items = int(getattr(session, 'max_read_batch_items', 64))
    use_batch = bool(getattr(session, 'supports_read_batch', False))

    reqs: list[tuple[int, int, int, int, int]] = []
    off = 0
    while off < total_bytes:
        sz = min(max_chunk, total_bytes - off)
        reqs.append((base_addr + off, sz, owner_slot, expected_owner, span))
        off += sz

    if not reqs:
        return b''
    if not use_batch or len(reqs) == 1:
        return b''.join(session.read(*r) for r in reqs)

    parts: list[bytes] = []
    group: list[tuple[int, int, int, int, int]] = []
    group_bytes = 0
    for req in reqs:
        if group and (len(group) >= max_batch_items or group_bytes + req[1] > max_batch_bytes):
            parts.extend(session.read_batch(group))
            group = []
            group_bytes = 0
        group.append(req)
        group_bytes += req[1]
    if group:
        parts.extend(session.read_batch(group))
    return b''.join(parts)


class DataStoreBridge:
    """Cached, pure read-only reader for Frontier's native C++ DataStore."""

    def __init__(self) -> None:
        self._header: DataStoreHeader | None = None
        self._sym_cache: dict[int, str] = {0: ''}
        self._last_root_sig: tuple[tuple[int, str], ...] = ()

    def invalidate(self) -> None:
        self._header = None
        self._sym_cache = {0: ''}
        self._last_root_sig = ()

    def _profile(self, session, game: dict[str, Any]) -> tuple[str, DataStoreBuildProfile] | None:
        build_id = getattr(session, 'build_id', None) or game.get('build_id')
        if not isinstance(build_id, str):
            return None
        profile = KNOWN_DATASTORE_PROFILES_BY_BUILD.get(build_id)
        if profile is None:
            return None
        return build_id, profile

    def _identity_tuple(self, session, game: dict[str, Any]) -> tuple[str, int, str] | None:
        build_id = getattr(session, 'build_id', None) or game.get('build_id')
        pid = game.get('pid')
        creation = str(game.get('creation', ''))
        if not isinstance(build_id, str) or type(pid) is not int or not creation:
            return None
        return build_id, pid, creation

    def ensure_header(self, session, game: dict[str, Any]) -> DataStoreHeader | None:
        """Resolve DataStore singleton and refresh dynamic node-table / StringTable bounds inside an active packet."""
        ident = self._identity_tuple(session, game)
        prof_pair = self._profile(session, game)
        if ident is None or prof_pair is None:
            return None
        build_id, pid, creation = ident
        _, profile = prof_pair
        mb = getattr(session, 'module_base', None)
        if not isinstance(mb, int) or mb <= 0:
            return None

        expected_vt = mb + profile.vtable_rva
        same_proc = (
            self._header is not None
            and self._header.build_id == build_id
            and self._header.pid == pid
            and self._header.creation == creation
            and self._header.module_base == mb
        )
        prev_st_base = self._header.st_base if same_proc and self._header is not None else 0
        if not same_proc:
            self.invalidate()

        slab_base = self._header.slab_base if same_proc and self._header is not None else 0
        real_ds = self._header.real_ds if same_proc and self._header is not None else 0
        hdr_raw: bytes | None = None

        # Fast path: reuse cached (slab_base, real_ds) and refresh the 0x160-byte header in 1 read
        # so dynamic DataStore node-table reallocations (e.g. opening /outfitting) and StringTable
        # st_count growth are always picked up immediately.
        if same_proc and _is_plausible_user_ptr(slab_base) and _is_plausible_user_ptr(real_ds):
            try:
                raw = session.read(real_ds, 0x160, mb + profile.pool_slab_rva, slab_base, 0x300)
                if struct.unpack_from('<Q', raw, 0)[0] == expected_vt:
                    hdr_raw = raw
            except PacketAnchorChanged:
                if _packet_invalidated(session):
                    raise
                hdr_raw = None
            except (NativeReadError, ValueError):
                hdr_raw = None

        if hdr_raw is None:
            slab_raw = session.module_batch([(profile.pool_slab_rva, 8)])[0]
            slab_base = struct.unpack('<Q', slab_raw)[0]
            real_ds = 0
            if _is_plausible_user_ptr(slab_base):
                cand = slab_base + profile.slab_instance_offset
                try:
                    raw = session.read(cand, 0x160, mb + profile.pool_slab_rva, slab_base, 0x300)
                    if struct.unpack_from('<Q', raw, 0)[0] == expected_vt:
                        real_ds = cand
                        hdr_raw = raw
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                    real_ds = 0
                except (NativeReadError, ValueError):
                    real_ds = 0

        if not real_ds or hdr_raw is None:
            return None

        cap = struct.unpack_from('<Q', hdr_raw, 0x18)[0]
        nodes_ptr = struct.unpack_from('<Q', hdr_raw, 0x28)[0]
        root_idx = struct.unpack_from('<I', hdr_raw, 0x30)[0]
        st_stride = struct.unpack_from('<Q', hdr_raw, 0x108 + 0x10)[0]
        st_start = struct.unpack_from('<Q', hdr_raw, 0x108 + 0x18)[0]
        st_cap_bytes = struct.unpack_from('<Q', hdr_raw, 0x108 + 0x28)[0]
        st_base = struct.unpack_from('<Q', hdr_raw, 0x108 + 0x30)[0]
        st_count = struct.unpack_from('<H', hdr_raw, 0x108 + 0x42)[0]

        max_span = int(getattr(session, 'effective_max_owner_span', 16 * 1024 * 1024))
        if (
            not (1 <= cap <= _MAX_NODES_CAP)
            or root_idx >= cap
            or not _is_plausible_user_ptr(nodes_ptr)
            or not _is_plausible_user_ptr(st_start)
            or not _is_plausible_user_ptr(st_base)
            or st_stride != 16
            or not (64 <= st_cap_bytes <= min(16 * 1024 * 1024, max_span))
            or not (st_start < st_base <= st_start + st_cap_bytes)
            or int(cap) * _NODE_SIZE > max_span
        ):
            return None

        if prev_st_base and int(st_base) != prev_st_base:
            self._sym_cache = {0: ''}
            if hasattr(self, '_last_root_sig'):
                self._last_root_sig = ()

        header = DataStoreHeader(
            build_id=build_id,
            pid=pid,
            creation=creation,
            module_base=mb,
            real_ds=real_ds,
            slab_base=slab_base,
            nodes_ptr=nodes_ptr,
            capacity=int(cap),
            total_nodes_bytes=int(cap) * _NODE_SIZE,
            root_idx=int(root_idx),
            st_stride=int(st_stride),
            st_start=int(st_start),
            st_cap_bytes=int(st_cap_bytes),
            st_base=int(st_base),
            st_count=int(st_count),
        )
        self._header = header
        return header

    def resolve_symbols(
        self,
        session,
        hdr: DataStoreHeader,
        sym_ids: set[int],
        *,
        force: bool = False,
    ) -> dict[int, str]:
        """Resolve symbol IDs using batched owned reads (``force=True`` bypasses cache for recycled slots)."""
        if force:
            missing = sorted(sid for sid in sym_ids if sid)
        else:
            missing = sorted(sid for sid in sym_ids if sid and sid not in self._sym_cache)
        if not missing:
            return self._sym_cache

        st_owner_slot = hdr.real_ds + 0x108 + 0x18
        min_slot = hdr.st_start
        use_batch = bool(getattr(session, 'supports_read_batch', False))
        max_items = int(getattr(session, 'max_read_batch_items', 64))

        valid_slots: list[tuple[int, int]] = []
        st_end = hdr.st_start + hdr.st_cap_bytes
        for sid in missing:
            slot_addr = hdr.st_base - sid * hdr.st_stride
            if min_slot <= slot_addr <= hdr.st_base and slot_addr + 8 <= st_end:
                valid_slots.append((sid, slot_addr))
            elif force:
                self._sym_cache.pop(sid, None)

        # Step 1: read symbol string pointers in batches
        ptrs: list[tuple[int, int, int]] = []
        resolved_sids: set[int] = set()
        if use_batch and len(valid_slots) > 1:
            for i0 in range(0, len(valid_slots), max_items):
                chunk = valid_slots[i0:i0 + max_items]
                reqs = [(slot_addr, 8, st_owner_slot, hdr.st_start, hdr.st_cap_bytes) for _, slot_addr in chunk]
                try:
                    results = session.read_batch(reqs)
                    for (sid, slot_addr), raw in zip(chunk, results):
                        ptr = struct.unpack('<Q', raw)[0]
                        if _is_plausible_user_ptr(ptr):
                            ptrs.append((sid, slot_addr, ptr))
                        elif force:
                            self._sym_cache.pop(sid, None)
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                    for sid, slot_addr in chunk:
                        try:
                            raw = session.read(slot_addr, 8, st_owner_slot, hdr.st_start, hdr.st_cap_bytes)
                            ptr = struct.unpack('<Q', raw)[0]
                            if _is_plausible_user_ptr(ptr):
                                ptrs.append((sid, slot_addr, ptr))
                            elif force:
                                self._sym_cache.pop(sid, None)
                        except PacketAnchorChanged:
                            if _packet_invalidated(session):
                                raise
                            if force:
                                self._sym_cache.pop(sid, None)
                        except (NativeReadError, ValueError):
                            if force:
                                self._sym_cache.pop(sid, None)
                except (NativeReadError, ValueError):
                    for sid, slot_addr in chunk:
                        try:
                            raw = session.read(slot_addr, 8, st_owner_slot, hdr.st_start, hdr.st_cap_bytes)
                            ptr = struct.unpack('<Q', raw)[0]
                            if _is_plausible_user_ptr(ptr):
                                ptrs.append((sid, slot_addr, ptr))
                            elif force:
                                self._sym_cache.pop(sid, None)
                        except PacketAnchorChanged:
                            if _packet_invalidated(session):
                                raise
                            if force:
                                self._sym_cache.pop(sid, None)
                        except (NativeReadError, ValueError):
                            if force:
                                self._sym_cache.pop(sid, None)
        else:
            for sid, slot_addr in valid_slots:
                try:
                    raw = session.read(slot_addr, 8, st_owner_slot, hdr.st_start, hdr.st_cap_bytes)
                    ptr = struct.unpack('<Q', raw)[0]
                    if _is_plausible_user_ptr(ptr):
                        ptrs.append((sid, slot_addr, ptr))
                    elif force:
                        self._sym_cache.pop(sid, None)
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                    if force:
                        self._sym_cache.pop(sid, None)
                except (NativeReadError, ValueError):
                    if force:
                        self._sym_cache.pop(sid, None)

        # Step 2: read symbol C-strings at ptr + 6 in batches
        if use_batch and len(ptrs) > 1:
            for i0 in range(0, len(ptrs), max_items):
                chunk = ptrs[i0:i0 + max_items]
                reqs = [(ptr + 6, 64, slot_addr, ptr, 80) for _, slot_addr, ptr in chunk]
                try:
                    results = session.read_batch(reqs)
                    for (sid, _, _), raw_s in zip(chunk, results):
                        nul = raw_s.find(b'\x00')
                        name = (raw_s[:nul] if nul >= 0 else raw_s).decode('utf-8', errors='replace')
                        if name:
                            self._sym_cache[sid] = name
                            resolved_sids.add(sid)
                        elif force:
                            self._sym_cache.pop(sid, None)
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                    for sid, slot_addr, ptr in chunk:
                        try:
                            raw_s = session.read(ptr + 6, 64, slot_addr, ptr, 80)
                            nul = raw_s.find(b'\x00')
                            name = (raw_s[:nul] if nul >= 0 else raw_s).decode('utf-8', errors='replace')
                            if name:
                                self._sym_cache[sid] = name
                                resolved_sids.add(sid)
                            elif force:
                                self._sym_cache.pop(sid, None)
                        except PacketAnchorChanged:
                            if _packet_invalidated(session):
                                raise
                            if force:
                                self._sym_cache.pop(sid, None)
                        except (NativeReadError, ValueError):
                            if force:
                                self._sym_cache.pop(sid, None)
                except (NativeReadError, ValueError):
                    for sid, slot_addr, ptr in chunk:
                        try:
                            raw_s = session.read(ptr + 6, 64, slot_addr, ptr, 80)
                            nul = raw_s.find(b'\x00')
                            name = (raw_s[:nul] if nul >= 0 else raw_s).decode('utf-8', errors='replace')
                            if name:
                                self._sym_cache[sid] = name
                                resolved_sids.add(sid)
                            elif force:
                                self._sym_cache.pop(sid, None)
                        except PacketAnchorChanged:
                            if _packet_invalidated(session):
                                raise
                            if force:
                                self._sym_cache.pop(sid, None)
                        except (NativeReadError, ValueError):
                            if force:
                                self._sym_cache.pop(sid, None)
        else:
            for sid, slot_addr, ptr in ptrs:
                try:
                    raw_s = session.read(ptr + 6, 64, slot_addr, ptr, 80)
                    nul = raw_s.find(b'\x00')
                    name = (raw_s[:nul] if nul >= 0 else raw_s).decode('utf-8', errors='replace')
                    if name:
                        self._sym_cache[sid] = name
                        resolved_sids.add(sid)
                    elif force:
                        self._sym_cache.pop(sid, None)
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                    if force:
                        self._sym_cache.pop(sid, None)
                except (NativeReadError, ValueError):
                    if force:
                        self._sym_cache.pop(sid, None)

        return self._sym_cache

    def _decode_list_value(
        self,
        session,
        hdr: DataStoreHeader,
        profile: DataStoreBuildProfile,
        val_ptr: int,
        owner_slot: int,
        *,
        container_depth: int,
        visited: set[int],
    ) -> list[Any]:
        """Recursively decode a Cobra DataStore ``vt_list`` (``0x5114360``) array of ValueObjects."""
        if container_depth >= _MAX_CONTAINER_DEPTH or val_ptr in visited:
            return []
        visited.add(val_ptr)
        try:
            raw = session.read(val_ptr, 0x90, owner_slot, val_ptr, 0x100)
        except PacketAnchorChanged:
            if _packet_invalidated(session):
                raise
            return []
        except (NativeReadError, ValueError):
            return []
        if len(raw) < 0x90:
            return []
        count = struct.unpack_from('<Q', raw, 0x80)[0]
        if count == 0 or count > _MAX_LIST_ITEMS:
            return []
        arr_ptr = struct.unpack_from('<Q', raw, 0x88)[0]
        arr_owner_slot = val_ptr + 0x88
        if not _is_plausible_user_ptr(arr_ptr):
            arr_ptr = struct.unpack_from('<Q', raw, 0x10)[0]
            arr_owner_slot = val_ptr + 0x10
            if not _is_plausible_user_ptr(arr_ptr):
                return []
        arr_bytes = int(count) * 8
        try:
            arr_raw = session.read(arr_ptr, arr_bytes, arr_owner_slot, arr_ptr, max(0x40, arr_bytes + 0x20))
        except PacketAnchorChanged:
            if _packet_invalidated(session):
                raise
            return []
        except (NativeReadError, ValueError):
            return []
        if len(arr_raw) < arr_bytes:
            return []
        items: list[Any] = []
        for i in range(int(count)):
            ep = struct.unpack_from('<Q', arr_raw, i * 8)[0]
            if not _is_plausible_user_ptr(ep):
                items.append(None)
                continue
            items.append(
                self._read_and_decode_value_ptr(
                    session,
                    hdr,
                    profile,
                    ep,
                    arr_ptr + i * 8,
                    container_depth=container_depth + 1,
                    visited=visited,
                )
            )
        return items

    def _decode_reactive_value(
        self,
        session,
        hdr: DataStoreHeader,
        profile: DataStoreBuildProfile,
        val_ptr: int,
        owner_slot: int,
        *,
        container_depth: int,
        visited: set[int],
    ) -> dict[str, Any]:
        """Recursively decode a Cobra DataStore ``vt_reactive`` (``0x5114478``) intrusive hash map."""
        if container_depth >= _MAX_CONTAINER_DEPTH or val_ptr in visited:
            return {}
        visited.add(val_ptr)
        try:
            raw = session.read(val_ptr, 0x40, owner_slot, val_ptr, 0x80)
        except PacketAnchorChanged:
            if _packet_invalidated(session):
                raise
            return {}
        except (NativeReadError, ValueError):
            return {}
        if len(raw) < 0x30:
            return {}
        bkt_arr = struct.unpack_from('<Q', raw, 0x10)[0]
        nbkts = struct.unpack_from('<Q', raw, 0x18)[0]
        cnt = struct.unpack_from('<Q', raw, 0x28)[0]
        if cnt == 0 or cnt > _MAX_REACTIVE_ITEMS or not (1 <= nbkts <= _MAX_REACTIVE_BUCKETS):
            return {}
        if not _is_plausible_user_ptr(bkt_arr):
            return {}
        bkt_bytes = int(nbkts) * 8
        try:
            braw = session.read(bkt_arr, bkt_bytes, val_ptr + 0x10, bkt_arr, bkt_bytes + 0x20)
        except PacketAnchorChanged:
            if _packet_invalidated(session):
                raise
            return {}
        except (NativeReadError, ValueError):
            return {}
        if len(braw) < bkt_bytes:
            return {}

        entries: list[tuple[int, int, int]] = []
        needed_syms: set[int] = set()
        seen_nodes: set[int] = set()
        for bi in range(int(nbkts)):
            if len(entries) >= _MAX_REACTIVE_ITEMS:
                break
            head_addr = bkt_arr + bi * 8
            prev_slot = head_addr
            node_p = struct.unpack_from('<Q', braw, bi * 8)[0]
            chain_guard = 0
            while (
                node_p != head_addr
                and _is_plausible_user_ptr(node_p)
                and node_p not in seen_nodes
                and chain_guard < 32
                and len(entries) < _MAX_REACTIVE_ITEMS
            ):
                seen_nodes.add(node_p)
                chain_guard += 1
                try:
                    nraw = session.read(node_p, 0x20, prev_slot, node_p, 0x40)
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                    break
                except (NativeReadError, ValueError):
                    break
                if len(nraw) < 0x18:
                    break
                next_p = struct.unpack_from('<Q', nraw, 0x00)[0]
                sym_id = int(struct.unpack_from('<H', nraw, 0x08)[0])
                val_p = struct.unpack_from('<Q', nraw, 0x10)[0]
                entries.append((sym_id, node_p + 0x10, val_p))
                if sym_id and sym_id not in self._sym_cache:
                    needed_syms.add(sym_id)
                prev_slot = node_p
                node_p = next_p

        if needed_syms:
            self.resolve_symbols(session, hdr, needed_syms)

        out: dict[str, Any] = {}
        for sym_id, val_owner_slot, val_p in entries:
            key = self._sym_cache.get(sym_id, f'<sym:{sym_id}>') if sym_id else ''
            if not key:
                continue
            if _is_plausible_user_ptr(val_p):
                out[key] = self._read_and_decode_value_ptr(
                    session,
                    hdr,
                    profile,
                    val_p,
                    val_owner_slot,
                    container_depth=container_depth + 1,
                    visited=visited,
                )
            else:
                out[key] = None
        return out

    def _read_and_decode_value_ptr(
        self,
        session,
        hdr: DataStoreHeader,
        profile: DataStoreBuildProfile,
        val_ptr: int,
        owner_slot: int,
        *,
        container_depth: int,
        visited: set[int],
    ) -> Any:
        try:
            vraw = session.read(val_ptr, 0x20, owner_slot, val_ptr, 0x40)
        except PacketAnchorChanged:
            if _packet_invalidated(session):
                raise
            return None
        except (NativeReadError, ValueError):
            return None
        if len(vraw) < 0x18:
            return None
        return self._decode_value_raw(
            session,
            hdr,
            profile,
            val_ptr,
            vraw,
            owner_slot=owner_slot,
            container_depth=container_depth,
            visited=visited,
        )

    def _decode_value_raw(
        self,
        session,
        hdr: DataStoreHeader,
        profile: DataStoreBuildProfile,
        val_ptr: int,
        vraw: bytes,
        *,
        owner_slot: int | None = None,
        container_depth: int = 0,
        visited: set[int] | None = None,
    ) -> Any:
        vt = struct.unpack_from('<Q', vraw, 0)[0]
        vt_rva = vt - hdr.module_base
        q10 = struct.unpack_from('<Q', vraw, 0x10)[0]
        if vt_rva == profile.vt_bool:
            return bool(q10 & 0xFF)
        if vt_rva == profile.vt_i32:
            return struct.unpack('<i', struct.pack('<I', q10 & 0xFFFFFFFF))[0]
        if vt_rva == profile.vt_u32:
            return int(q10 & 0xFFFFFFFF)
        if vt_rva == profile.vt_i64:
            return struct.unpack('<q', struct.pack('<Q', q10))[0]
        if vt_rva == profile.vt_u64:
            return int(q10)
        if vt_rva == profile.vt_f32:
            fval = struct.unpack('<f', struct.pack('<I', q10 & 0xFFFFFFFF))[0]
            return round(fval, 4) if math.isfinite(fval) else None
        if vt_rva == profile.vt_str:
            if not _is_plausible_user_ptr(q10):
                return None
            try:
                shdr = session.read(q10, 0x80, val_ptr + 0x10, q10, 0x200)
                return self._finish_string_decode(session, val_ptr, q10, shdr)
            except PacketAnchorChanged:
                if _packet_invalidated(session):
                    raise
                return None
            except (NativeReadError, ValueError):
                return None
        if vt_rva == profile.vt_list:
            if owner_slot is not None:
                return self._decode_list_value(
                    session,
                    hdr,
                    profile,
                    val_ptr,
                    owner_slot,
                    container_depth=container_depth,
                    visited=set() if visited is None else visited,
                )
            return []
        if vt_rva == profile.vt_reactive:
            if owner_slot is not None:
                return self._decode_reactive_value(
                    session,
                    hdr,
                    profile,
                    val_ptr,
                    owner_slot,
                    container_depth=container_depth,
                    visited=set() if visited is None else visited,
                )
            return {}
        return None

    def _decode_values_batch(
        self,
        session,
        hdr: DataStoreHeader,
        profile: DataStoreBuildProfile,
        items: list[tuple[int, int]],
    ) -> dict[int, Any]:
        """Batch-decode ``[(node_idx, val_ptr), ...]`` into ``{node_idx: value}``."""
        if not items:
            return {}
        use_batch = bool(getattr(session, 'supports_read_batch', False))
        max_items = int(getattr(session, 'max_read_batch_items', 64))
        vraw_by_idx: dict[int, tuple[int, bytes]] = {}

        if use_batch and len(items) > 1:
            for i0 in range(0, len(items), max_items):
                chunk = items[i0:i0 + max_items]
                reqs = [(vp, 0x20, hdr.nodes_ptr + idx * _NODE_SIZE + 0x18, vp, 0x20) for idx, vp in chunk]
                try:
                    results = session.read_batch(reqs)
                    for (idx, vp), vraw in zip(chunk, results):
                        vraw_by_idx[idx] = (vp, vraw)
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                    for idx, vp in chunk:
                        try:
                            vraw = session.read(vp, 0x20, hdr.nodes_ptr + idx * _NODE_SIZE + 0x18, vp, 0x20)
                            vraw_by_idx[idx] = (vp, vraw)
                        except PacketAnchorChanged:
                            if _packet_invalidated(session):
                                raise
                        except (NativeReadError, ValueError):
                            pass
                except (NativeReadError, ValueError):
                    for idx, vp in chunk:
                        try:
                            vraw = session.read(vp, 0x20, hdr.nodes_ptr + idx * _NODE_SIZE + 0x18, vp, 0x20)
                            vraw_by_idx[idx] = (vp, vraw)
                        except PacketAnchorChanged:
                            if _packet_invalidated(session):
                                raise
                        except (NativeReadError, ValueError):
                            pass
        else:
            for idx, vp in items:
                try:
                    vraw = session.read(vp, 0x20, hdr.nodes_ptr + idx * _NODE_SIZE + 0x18, vp, 0x20)
                    vraw_by_idx[idx] = (vp, vraw)
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                except (NativeReadError, ValueError):
                    pass

        # Decode scalars immediately and batch string header reads!
        out: dict[int, Any] = {}
        str_reads: list[tuple[int, int, int]] = []
        for idx, (vp, vraw) in vraw_by_idx.items():
            vt_rva = struct.unpack_from('<Q', vraw, 0)[0] - hdr.module_base
            q10 = struct.unpack_from('<Q', vraw, 0x10)[0]
            if vt_rva == profile.vt_str:
                if _is_plausible_user_ptr(q10):
                    str_reads.append((idx, vp, q10))
                else:
                    out[idx] = None
            else:
                try:
                    out[idx] = self._decode_value_raw(
                        session,
                        hdr,
                        profile,
                        vp,
                        vraw,
                        owner_slot=hdr.nodes_ptr + idx * _NODE_SIZE + 0x18,
                    )
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                    out[idx] = None
                except (NativeReadError, ValueError):
                    out[idx] = None

        if use_batch and len(str_reads) > 1:
            for i0 in range(0, len(str_reads), max_items):
                chunk = str_reads[i0:i0 + max_items]
                reqs = [(q10, 0x80, vp + 0x10, q10, 0x200) for _, vp, q10 in chunk]
                batch_hdrs: list[tuple[int, int, int, bytes]] | None = None
                try:
                    results = session.read_batch(reqs)
                    batch_hdrs = [
                        (idx, vp, q10, shdr)
                        for (idx, vp, q10), shdr in zip(chunk, results)
                    ]
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                except (NativeReadError, ValueError):
                    pass
                if batch_hdrs is not None:
                    for idx, vp, q10, shdr in batch_hdrs:
                        try:
                            out[idx] = self._finish_string_decode(session, vp, q10, shdr)
                        except PacketAnchorChanged:
                            if _packet_invalidated(session):
                                raise
                            out[idx] = None
                        except (NativeReadError, ValueError):
                            out[idx] = None
                else:
                    for idx, vp, q10 in chunk:
                        try:
                            shdr = session.read(q10, 0x80, vp + 0x10, q10, 0x200)
                            out[idx] = self._finish_string_decode(session, vp, q10, shdr)
                        except PacketAnchorChanged:
                            if _packet_invalidated(session):
                                raise
                            out[idx] = None
                        except (NativeReadError, ValueError):
                            out[idx] = None
        else:
            for idx, vp, q10 in str_reads:
                try:
                    shdr = session.read(q10, 0x80, vp + 0x10, q10, 0x200)
                    out[idx] = self._finish_string_decode(session, vp, q10, shdr)
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                    out[idx] = None
                except (NativeReadError, ValueError):
                    out[idx] = None
        return out

    @staticmethod
    def _finish_string_decode(session, vp: int, q10: int, shdr: bytes) -> str | None:
        slen = struct.unpack_from('<Q', shdr, 0)[0]
        if slen == 0:
            return ''
        if slen > 4096:
            return None
        if slen <= 0x80 - 0x14:
            raw_txt = shdr[0x14:0x14 + slen]
        else:
            cap_len = min(int(slen), 1024)
            raw_txt = session.read(q10 + 0x14, cap_len, vp + 0x10, q10, 0x14 + cap_len)
        nul = raw_txt.find(b'\x00')
        if nul >= 0:
            raw_txt = raw_txt[:nul]
        return raw_txt.decode('utf-8', errors='replace')

    def list_root_contexts(self, session, game: dict[str, Any]) -> list[str] | None:
        """Ultra-fast (<1ms) list of currently active root contexts (e.g. 'outfitting', 'gameState')."""
        hdr = self.ensure_header(session, game)
        if hdr is None:
            return None
        nodes_owner_slot = hdr.real_ds + 0x28
        r0 = session.read(hdr.nodes_ptr + hdr.root_idx * _NODE_SIZE, _NODE_SIZE, nodes_owner_slot, hdr.nodes_ptr, hdr.total_nodes_bytes)
        child = struct.unpack_from('<I', r0, 4)[0]
        sids: list[int] = []
        seen: set[int] = set()
        while child != _NONE_IDX and child < hdr.capacity and child not in seen and len(sids) < 64:
            seen.add(child)
            cr = session.read(hdr.nodes_ptr + child * _NODE_SIZE, _NODE_SIZE, nodes_owner_slot, hdr.nodes_ptr, hdr.total_nodes_bytes)
            _, _, next_sib, _, sid, _, _ = struct.unpack_from('<4IHBB', cr, 0)
            sids.append(int(sid))
            child = next_sib
        syms = self.resolve_symbols(session, hdr, set(sids), force=True)
        return [syms.get(sid, f'<sym:{sid}>') for sid in sids]

    def read_path(self, session, game: dict[str, Any], path: str) -> tuple[bool, Any]:
        """O(depth + siblings) direct lookup of a single DataStore property (e.g. '/gameState/isSupercruise').

        Returns ``(found, value)``.
        """
        prof_pair = self._profile(session, game)
        hdr = self.ensure_header(session, game)
        if hdr is None or prof_pair is None:
            return False, None
        _, profile = prof_pair
        parts = [p for p in path.strip('/').split('/') if p]
        if not parts:
            return False, None

        nodes_owner_slot = hdr.real_ds + 0x28
        cur = hdr.root_idx
        cur_raw = session.read(hdr.nodes_ptr + cur * _NODE_SIZE, _NODE_SIZE, nodes_owner_slot, hdr.nodes_ptr, hdr.total_nodes_bytes)

        for seg in parts:
            child = struct.unpack_from('<I', cur_raw, 4)[0]
            matched_idx = None
            matched_raw = None
            seen: set[int] = set()
            while child != _NONE_IDX and child < hdr.capacity and child not in seen and len(seen) < 256:
                seen.add(child)
                cr = session.read(hdr.nodes_ptr + child * _NODE_SIZE, _NODE_SIZE, nodes_owner_slot, hdr.nodes_ptr, hdr.total_nodes_bytes)
                _, _, next_sib, _, sid, _, _ = struct.unpack_from('<4IHBB', cr, 0)
                if sid not in self._sym_cache:
                    self.resolve_symbols(session, hdr, {int(sid)})
                if self._sym_cache.get(int(sid)) == seg:
                    matched_idx = child
                    matched_raw = cr
                    break
                child = next_sib
            if matched_idx is None or matched_raw is None:
                return False, None
            cur = matched_idx
            cur_raw = matched_raw

        _, _, _, _, _, node_type, _ = struct.unpack_from('<4IHBB', cur_raw, 0)
        val_ptr, has_val_q = struct.unpack_from('<2Q', cur_raw, 0x18)
        if node_type != 1 or (has_val_q & 0xFF) == 0 or not _is_plausible_user_ptr(val_ptr):
            return True, None
        decoded = self._decode_values_batch(session, hdr, profile, [(cur, val_ptr)])
        return True, decoded.get(cur)

    def _capture_node_table(
        self,
        session,
        hdr: DataStoreHeader,
    ) -> tuple[dict[int, tuple[int, int, int, int, int, bool, int]], list[str]] | None:
        """Read the flat DataStore node table once and return ``(nodes_map, root_context_names)``.

        Always force-refreshes the top-level root context symbols (~6-12 entries) and flushes
        ``_sym_cache`` whenever contexts mount/unmount so Frontier's recycled StringTable IDs
        (e.g. ``/outfitting``) never collide with stale cached strings from freed slots.
        """
        node_buf = _read_chunked(
            session,
            hdr.nodes_ptr,
            hdr.total_nodes_bytes,
            hdr.real_ds + 0x28,
            hdr.nodes_ptr,
            hdr.total_nodes_bytes,
        )
        n_total = len(node_buf) // _NODE_SIZE
        nodes: dict[int, tuple[int, int, int, int, int, bool, int]] = {}
        for idx in range(n_total):
            o = idx * _NODE_SIZE
            parent, first_child, next_sib, _prev, sym_id, node_type, _gen = struct.unpack_from('<4IHBB', node_buf, o)
            val_ptr, has_val_q = struct.unpack_from('<2Q', node_buf, o + 0x18)
            has_val = (has_val_q & 0xFF) != 0
            if node_type in (0, 1) and (sym_id != 0 or idx == hdr.root_idx or has_val):
                nodes[idx] = (parent, first_child, next_sib, int(sym_id), int(val_ptr), has_val, int(node_type))
        if hdr.root_idx not in nodes:
            return None

        # Collect only live top-level root context children and force-resolve their symbol IDs
        root_sids: list[int] = []
        child = nodes[hdr.root_idx][1]
        seen_r: set[int] = set()
        while child != _NONE_IDX and child in nodes and child not in seen_r and len(root_sids) < 128:
            seen_r.add(child)
            root_sids.append(nodes[child][3])
            child = nodes[child][2]
        if root_sids:
            self.resolve_symbols(session, hdr, set(root_sids), force=True)

        root_sig = tuple((sid, self._sym_cache.get(sid, '')) for sid in root_sids)
        if root_sig != self._last_root_sig:
            # Flush stale symbols from unmounted/recycled contexts while keeping freshly resolved roots
            fresh_roots = {0: ''}
            for sid, nm in root_sig:
                if sid and nm:
                    fresh_roots[sid] = nm
            self._sym_cache = fresh_roots
            self._last_root_sig = root_sig

        root_names = [self._sym_cache.get(sid, f'<sym:{sid}>') for sid in root_sids]
        return nodes, root_names

    def decode_captured_subtrees(
        self,
        session,
        capture: tuple[DataStoreHeader, DataStoreBuildProfile, dict[int, tuple[int, int, int, int, int, bool, int]], list[str]],
        specs: list[tuple[str, int, int]] | tuple[tuple[str, int, int], ...],
        *,
        include_extra_roots: tuple[int, int] | None = None,
        extra_root_exclude: set[str] | None = None,
    ) -> tuple[list[str], dict[str, dict[str, Any]]]:
        """Decode requested subtrees from an already-captured DataStore node table (zero extra 768KB reads)."""
        hdr, profile, nodes, root_names = capture
        eff_specs: list[tuple[str, int, int]] = list(specs)
        if include_extra_roots is not None:
            ex_depth, ex_props = include_extra_roots
            excluded = set(extra_root_exclude or ())
            for p, _, _ in specs:
                segs = [seg for seg in p.strip('/').split('/') if seg]
                if segs:
                    excluded.add(segs[0])
            for rname in root_names:
                if rname not in excluded:
                    eff_specs.append((f'/{rname}', ex_depth, ex_props))

        # Locate each requested subtree root (resolving live path-level symbols on demand)
        # and gather live property value pointers + reachable symbol IDs once.
        resolved_targets: list[tuple[str, int, int]] = []
        val_requests: list[tuple[int, int]] = []
        seen_val_idx: set[int] = set()
        needed_live_syms: set[int] = set()

        for path, max_depth, max_properties in eff_specs:
            target_idx = hdr.root_idx
            for seg in [p for p in path.strip('/').split('/') if p]:
                child = nodes[target_idx][1]
                level_children: list[int] = []
                level_missing: set[int] = set()
                seen_c: set[int] = set()
                while child != _NONE_IDX and child in nodes and child not in seen_c:
                    seen_c.add(child)
                    level_children.append(child)
                    csid = nodes[child][3]
                    if csid and csid not in self._sym_cache:
                        level_missing.add(csid)
                    child = nodes[child][2]
                if level_missing:
                    self.resolve_symbols(session, hdr, level_missing)
                found_c = None
                for cid in level_children:
                    if self._sym_cache.get(nodes[cid][3]) == seg:
                        found_c = cid
                        break
                if found_c is None:
                    target_idx = -1
                    break
                target_idx = found_c
            if target_idx < 0:
                continue
            resolved_targets.append((path, target_idx, max_depth))
            local_count = 0

            def collect(idx: int, depth: int) -> None:
                nonlocal local_count
                if depth > max_depth or idx not in nodes or local_count >= max_properties:
                    return
                _, fc, _, sid, vp, hv, nt = nodes[idx]
                if sid and sid not in self._sym_cache:
                    needed_live_syms.add(sid)
                if nt == 1 and hv and _is_plausible_user_ptr(vp):
                    local_count += 1
                    if idx not in seen_val_idx:
                        seen_val_idx.add(idx)
                        val_requests.append((idx, vp))
                    return
                c = fc
                seen: set[int] = set()
                while c != _NONE_IDX and c in nodes and c not in seen and local_count < max_properties:
                    seen.add(c)
                    collect(c, depth + 1)
                    c = nodes[c][2]

            collect(target_idx, 0)

        if needed_live_syms:
            self.resolve_symbols(session, hdr, needed_live_syms)

        decoded_vals = self._decode_values_batch(session, hdr, profile, val_requests)

        out_trees: dict[str, dict[str, Any]] = {}
        for path, target_idx, max_depth in resolved_targets:
            def build(idx: int, depth: int) -> Any:
                if depth > max_depth or idx not in nodes:
                    return None
                _, fc, _, _, vp, hv, nt = nodes[idx]
                if nt == 1:
                    return decoded_vals.get(idx) if hv else None
                res: dict[str, Any] = {}
                c = fc
                seen: set[int] = set()
                while c != _NONE_IDX and c in nodes and c not in seen:
                    seen.add(c)
                    cname = self._sym_cache.get(nodes[c][3], f'<sym:{nodes[c][3]}>')
                    res[cname] = build(c, depth + 1)
                    c = nodes[c][2]
                return res

            built = build(target_idx, 0)
            out_trees[path] = built if isinstance(built, dict) else {'value': built}

        return root_names, out_trees

    def read_subtrees_with_capture(
        self,
        session,
        game: dict[str, Any],
        specs: list[tuple[str, int, int]] | tuple[tuple[str, int, int], ...],
        *,
        include_extra_roots: tuple[int, int] | None = None,
        extra_root_exclude: set[str] | None = None,
    ) -> tuple[
        list[str],
        dict[str, dict[str, Any]],
        tuple[DataStoreHeader, DataStoreBuildProfile, dict[int, tuple[int, int, int, int, int, bool, int]], list[str]],
    ] | None:
        """Read the DataStore node table ONCE, decode requested subtrees, and return the reusable capture."""
        prof_pair = self._profile(session, game)
        hdr = self.ensure_header(session, game)
        if hdr is None or prof_pair is None:
            return None
        _, profile = prof_pair

        captured = self._capture_node_table(session, hdr)
        if captured is None:
            return None
        nodes, root_names = captured
        capture = (hdr, profile, nodes, root_names)
        roots, out_trees = self.decode_captured_subtrees(
            session,
            capture,
            specs,
            include_extra_roots=include_extra_roots,
            extra_root_exclude=extra_root_exclude,
        )
        return roots, out_trees, capture

    def read_subtrees(
        self,
        session,
        game: dict[str, Any],
        specs: list[tuple[str, int, int]] | tuple[tuple[str, int, int], ...],
        *,
        include_extra_roots: tuple[int, int] | None = None,
        extra_root_exclude: set[str] | None = None,
    ) -> tuple[list[str], dict[str, dict[str, Any]]] | None:
        """Read the DataStore node table ONCE and decode multiple requested subtrees in one pass.

        Each spec is ``(path, max_depth, max_properties)``. When ``include_extra_roots=(depth, props)``
        is supplied, any active top-level root context not in ``extra_root_exclude`` is also decoded
        within those bounds from the same single node-table read.
        """
        res = self.read_subtrees_with_capture(
            session,
            game,
            specs,
            include_extra_roots=include_extra_roots,
            extra_root_exclude=extra_root_exclude,
        )
        if res is None:
            return None
        return res[0], res[1]

    def read_subtree(
        self,
        session,
        game: dict[str, Any],
        path: str = '/',
        *,
        max_depth: int = 6,
        max_properties: int = 4096,
    ) -> dict[str, Any] | None:
        """Pull the entire node table via 64 KB batched reads and decode the requested subtree."""
        res = self.read_subtrees(session, game, [(path, max_depth, max_properties)])
        if res is None:
            return None
        _, trees = res
        return trees.get(path)
