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

from collections.abc import Iterator, Mapping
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
_NODE_STRUCT = struct.Struct('<4IHBB4x2Q')
_MAX_NODES_CAP = 65536
_INCR_MAX_VISITED = 160
_MAX_CONTAINER_DEPTH = 3
_MAX_LIST_ITEMS = 128
_MAX_REACTIVE_BUCKETS = 256
_MAX_REACTIVE_ITEMS = 128


class _IncrementalMissError(Exception):
    """Internal signal when sparse incremental capture hits an unseen node index."""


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


def _batch_chunks(
    session,
    reqs: list[tuple[int, int, int, int, int]],
) -> list[list[tuple[int, int, int, int, int]]]:
    """Split read requests into chunks honoring item, byte, and 3960-char wire limits."""
    max_items = max(1, min(int(getattr(session, 'max_read_batch_items', 64)), 64))
    max_batch_bytes = max(1, int(getattr(session, 'effective_max_batch_bytes', 32768)))
    max_line_chars = max(128, int(getattr(session, 'max_read_batch_line_chars', 3960)))
    chunks: list[list[tuple[int, int, int, int, int]]] = []
    group: list[tuple[int, int, int, int, int]] = []
    group_bytes = 0
    group_chars = 10  # len('read_batch')
    for req in reqs:
        addr, size, owner_slot, expected_owner, span = req
        tok_len = len(f'{addr:#x}:{size}:{owner_slot:#x}:{expected_owner:#x}:{span:#x}')
        if group and (
            len(group) >= max_items
            or group_bytes + size > max_batch_bytes
            or group_chars + 1 + tok_len > max_line_chars
        ):
            chunks.append(group)
            group = []
            group_bytes = 0
            group_chars = 10
        group.append(req)
        group_bytes += size
        group_chars += 1 + tok_len
    if group:
        chunks.append(group)
    return chunks


def _exec_read_batch(
    session,
    reqs: list[tuple[int, int, int, int, int]],
) -> list[bytes | None]:
    """Execute read requests using bounded ``read_batch`` with safe serial fallback."""
    if not reqs:
        return []
    use_batch = bool(getattr(session, 'supports_read_batch', False))
    out: list[bytes | None] = []
    if use_batch and len(reqs) > 1:
        for chunk in _batch_chunks(session, reqs):
            if len(chunk) == 1:
                try:
                    out.append(session.read(*chunk[0]))
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                    out.append(None)
                except (NativeReadError, ValueError):
                    out.append(None)
                continue
            try:
                results = session.read_batch(chunk)
                if len(results) != len(chunk):
                    raise ValueError('read_batch_len_mismatch')
                out.extend(results)
            except PacketAnchorChanged:
                if _packet_invalidated(session):
                    raise
                for req in chunk:
                    try:
                        out.append(session.read(*req))
                    except PacketAnchorChanged:
                        if _packet_invalidated(session):
                            raise
                        out.append(None)
                    except (NativeReadError, ValueError):
                        out.append(None)
            except (NativeReadError, ValueError):
                for req in chunk:
                    try:
                        out.append(session.read(*req))
                    except PacketAnchorChanged:
                        if _packet_invalidated(session):
                            raise
                        out.append(None)
                    except (NativeReadError, ValueError):
                        out.append(None)
        return out

    for req in reqs:
        try:
            out.append(session.read(*req))
        except PacketAnchorChanged:
            if _packet_invalidated(session):
                raise
            out.append(None)
        except (NativeReadError, ValueError):
            out.append(None)
    return out


def _decode_utf8_cstr(raw_txt: bytes) -> str:
    nul = raw_txt.find(b'\x00')
    if nul >= 0:
        raw_txt = raw_txt[:nul]
    return raw_txt.decode('utf-8', errors='replace')


class _LazyNodeTable(Mapping[int, tuple[int, int, int, int, int, bool, int]]):
    """Lazy unpack wrapper over raw DataStore node bytes (full or sparse incremental)."""

    def __init__(
        self,
        buf: bytes | bytearray | memoryview | None,
        *,
        n_total: int,
        root_idx: int,
        sparse_slots: dict[int, bytes] | None = None,
    ) -> None:
        self._buf = buf
        self._n_total = n_total
        self._root_idx = root_idx
        self._sparse_slots = sparse_slots
        self._cache: dict[int, tuple[int, int, int, int, int, bool, int]] = {}
        self._invalid: set[int] = set()
        self._touched: set[int] = set()
        self._miss_raises = False
        self.unpacked_count = 0

    def _lookup(self, idx: int) -> tuple[int, int, int, int, int, bool, int] | None:
        if type(idx) is not int or not (0 <= idx < self._n_total):
            return None
        node = self._cache.get(idx)
        if node is not None:
            return node
        if idx in self._invalid:
            return None
        self._touched.add(idx)
        if self._buf is not None:
            off = idx * _NODE_SIZE
            parent, fc, ns, _prev, sid, nt, _gen, vp, hvq = _NODE_STRUCT.unpack_from(self._buf, off)
        else:
            assert self._sparse_slots is not None
            slot = self._sparse_slots.get(idx)
            if slot is None:
                if self._miss_raises:
                    raise _IncrementalMissError(idx)
                return None
            parent, fc, ns, _prev, sid, nt, _gen, vp, hvq = _NODE_STRUCT.unpack_from(slot, 0)
        self.unpacked_count += 1
        hv = (hvq & 0xFF) != 0
        if nt in (0, 1) and (sid != 0 or idx == self._root_idx or hv):
            node = (parent, fc, ns, sid, vp, hv, nt)
            self._cache[idx] = node
            return node
        self._invalid.add(idx)
        return None

    def __contains__(self, idx: object) -> bool:
        return type(idx) is int and self._lookup(idx) is not None

    def __getitem__(self, idx: int) -> tuple[int, int, int, int, int, bool, int]:
        node = self._lookup(idx)
        if node is None:
            raise KeyError(idx)
        return node

    def get(self, idx: int, default: Any = None) -> Any:
        node = self._lookup(idx)
        return default if node is None else node

    def _materialize_all(self) -> None:
        indices = range(self._n_total) if self._buf is not None else sorted(self._sparse_slots or ())
        for idx in indices:
            if idx not in self._cache and idx not in self._invalid:
                self._lookup(idx)

    def __iter__(self) -> Iterator[int]:
        self._materialize_all()
        return iter(self._cache)

    def __len__(self) -> int:
        self._materialize_all()
        return len(self._cache)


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
    for group in _batch_chunks(session, reqs):
        if len(group) == 1:
            parts.append(session.read(*group[0]))
        else:
            parts.extend(session.read_batch(group))
    return b''.join(parts)


class DataStoreBridge:
    """Cached, pure read-only reader for Frontier's native C++ DataStore."""

    def __init__(self) -> None:
        self._header: DataStoreHeader | None = None
        self._sym_cache: dict[int, str] = {0: ''}
        self._last_root_sig: tuple[tuple[int, str], ...] = ()
        self._incr_key: tuple[str, int, str, int, int, int, int, int] | None = None
        self._incr_indices: tuple[int, ...] = ()

    def invalidate(self) -> None:
        self._header = None
        self._sym_cache = {0: ''}
        self._last_root_sig = ()
        self._incr_key = None
        self._incr_indices = ()

    @staticmethod
    def _hdr_incr_key(hdr: DataStoreHeader) -> tuple[str, int, str, int, int, int, int, int]:
        return (
            hdr.build_id,
            hdr.pid,
            hdr.creation,
            hdr.module_base,
            hdr.real_ds,
            hdr.nodes_ptr,
            hdr.capacity,
            hdr.root_idx,
        )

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
            self._incr_key = None
            self._incr_indices = ()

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
        if valid_slots:
            reqs = [(slot_addr, 8, st_owner_slot, hdr.st_start, hdr.st_cap_bytes) for _, slot_addr in valid_slots]
            raws = _exec_read_batch(session, reqs)
            for (sid, slot_addr), raw in zip(valid_slots, raws):
                if raw is None or len(raw) < 8:
                    if force:
                        self._sym_cache.pop(sid, None)
                    continue
                ptr = struct.unpack('<Q', raw)[0]
                if _is_plausible_user_ptr(ptr):
                    ptrs.append((sid, slot_addr, ptr))
                elif force:
                    self._sym_cache.pop(sid, None)

        # Step 2: read symbol C-strings at ptr + 6 in batches
        if ptrs:
            reqs = [(ptr + 6, 64, slot_addr, ptr, 80) for _, slot_addr, ptr in ptrs]
            raws = _exec_read_batch(session, reqs)
            for (sid, _, _), raw_s in zip(ptrs, raws):
                if raw_s is None:
                    if force:
                        self._sym_cache.pop(sid, None)
                    continue
                name = _decode_utf8_cstr(raw_s)
                if name:
                    self._sym_cache[sid] = name
                    resolved_sids.add(sid)
                elif force:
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
        elem_ptrs: list[int] = [struct.unpack_from('<Q', arr_raw, i * 8)[0] for i in range(int(count))]
        valid_elems = [
            (i, ep, arr_ptr + i * 8)
            for i, ep in enumerate(elem_ptrs)
            if _is_plausible_user_ptr(ep)
        ]
        decoded = (
            self._decode_value_ptrs_batch(
                session,
                hdr,
                profile,
                valid_elems,
                container_depth=container_depth + 1,
                visited=visited,
            )
            if valid_elems
            else {}
        )
        return [
            decoded.get(i) if _is_plausible_user_ptr(ep) else None
            for i, ep in enumerate(elem_ptrs)
        ]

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
        frontier: list[tuple[int, int, int]] = []
        for bi in range(int(nbkts)):
            head_addr = bkt_arr + bi * 8
            node_p = struct.unpack_from('<Q', braw, bi * 8)[0]
            if node_p != head_addr and _is_plausible_user_ptr(node_p) and node_p not in seen_nodes:
                seen_nodes.add(node_p)
                frontier.append((head_addr, head_addr, node_p))

        chain_guard = 0
        while frontier and chain_guard < 32 and len(entries) < _MAX_REACTIVE_ITEMS:
            chain_guard += 1
            remaining = _MAX_REACTIVE_ITEMS - len(entries)
            wave = frontier[:remaining]
            reqs = [(node_p, 0x20, prev_slot, node_p, 0x40) for _, prev_slot, node_p in wave]
            raws = _exec_read_batch(session, reqs)
            next_frontier: list[tuple[int, int, int]] = []
            for (head_addr, _prev_slot, node_p), nraw in zip(wave, raws):
                if nraw is None or len(nraw) < 0x18:
                    continue
                next_p = struct.unpack_from('<Q', nraw, 0x00)[0]
                sym_id = struct.unpack_from('<H', nraw, 0x08)[0]
                val_p = struct.unpack_from('<Q', nraw, 0x10)[0]
                entries.append((sym_id, node_p + 0x10, val_p))
                if sym_id and sym_id not in self._sym_cache:
                    needed_syms.add(sym_id)
                if next_p != head_addr and _is_plausible_user_ptr(next_p) and next_p not in seen_nodes:
                    seen_nodes.add(next_p)
                    next_frontier.append((head_addr, node_p, next_p))
            frontier = next_frontier

        if needed_syms:
            self.resolve_symbols(session, hdr, needed_syms)

        out: dict[str, Any] = {}
        valid_entries: list[tuple[int, str, int, int]] = []
        for ei, (sym_id, val_owner_slot, val_p) in enumerate(entries):
            key = self._sym_cache.get(sym_id, f'<sym:{sym_id}>') if sym_id else ''
            if not key:
                continue
            if _is_plausible_user_ptr(val_p):
                valid_entries.append((ei, key, val_p, val_owner_slot))
            else:
                out[key] = None

        if valid_entries:
            decoded = self._decode_value_ptrs_batch(
                session,
                hdr,
                profile,
                [(ei, val_p, val_owner_slot) for ei, _key, val_p, val_owner_slot in valid_entries],
                container_depth=container_depth + 1,
                visited=visited,
            )
            for ei, key, _val_p, _slot in valid_entries:
                out[key] = decoded.get(ei)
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

    def _decode_value_ptrs_batch(
        self,
        session,
        hdr: DataStoreHeader,
        profile: DataStoreBuildProfile,
        items: list[tuple[Any, int, int]],
        *,
        container_depth: int = 0,
        visited: set[int] | None = None,
    ) -> dict[Any, Any]:
        """Batch-decode ``[(key, val_ptr, owner_slot), ...]`` including strings and pending >108 B payloads."""
        if not items:
            return {}
        reqs = [(vp, 0x20, owner_slot, vp, 0x20) for _key, vp, owner_slot in items]
        vraw_list = _exec_read_batch(session, reqs)

        out: dict[Any, Any] = {}
        str_reads: list[tuple[Any, int, int]] = []
        for (key, vp, owner_slot), vraw in zip(items, vraw_list):
            if vraw is None or len(vraw) < 0x18:
                continue
            vt_rva = struct.unpack_from('<Q', vraw, 0)[0] - hdr.module_base
            q10 = struct.unpack_from('<Q', vraw, 0x10)[0]
            if vt_rva == profile.vt_str:
                if _is_plausible_user_ptr(q10):
                    str_reads.append((key, vp, q10))
                else:
                    out[key] = None
            else:
                try:
                    out[key] = self._decode_value_raw(
                        session,
                        hdr,
                        profile,
                        vp,
                        vraw,
                        owner_slot=owner_slot,
                        container_depth=container_depth,
                        visited=visited,
                    )
                except PacketAnchorChanged:
                    if _packet_invalidated(session):
                        raise
                    out[key] = None
                except (NativeReadError, ValueError):
                    out[key] = None

        if str_reads:
            hdr_reqs = [(q10, 0x80, vp + 0x10, q10, 0x200) for _key, vp, q10 in str_reads]
            hdr_raws = _exec_read_batch(session, hdr_reqs)
            str_hdrs = [
                (key, vp, q10, shdr)
                for (key, vp, q10), shdr in zip(str_reads, hdr_raws)
                if shdr is not None
            ]
            for key, _vp, _q10 in str_reads:
                out.setdefault(key, None)
            if str_hdrs:
                out.update(self._decode_string_headers_batch(session, str_hdrs))
        return out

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
        ptr_items = [
            (idx, vp, hdr.nodes_ptr + idx * _NODE_SIZE + 0x18)
            for idx, vp in items
        ]
        return self._decode_value_ptrs_batch(session, hdr, profile, ptr_items)

    @staticmethod
    def _decode_string_headers_batch(
        session,
        str_hdrs: list[tuple[Any, int, int, bytes]],
    ) -> dict[Any, str | None]:
        out: dict[Any, str | None] = {}
        long_reqs: list[tuple[Any, int, int, int]] = []
        for key, vp, q10, shdr in str_hdrs:
            if len(shdr) < 8:
                out[key] = None
                continue
            slen = struct.unpack_from('<Q', shdr, 0)[0]
            if slen == 0:
                out[key] = ''
            elif slen > 4096:
                out[key] = None
            elif slen <= 0x80 - 0x14:
                out[key] = _decode_utf8_cstr(shdr[0x14:0x14 + slen])
            else:
                long_reqs.append((key, vp, q10, min(int(slen), 1024)))
        if long_reqs:
            reqs = [(q10 + 0x14, cap_len, vp + 0x10, q10, 0x14 + cap_len) for _key, vp, q10, cap_len in long_reqs]
            raws = _exec_read_batch(session, reqs)
            for (key, _vp, _q10, _cap_len), raw_txt in zip(long_reqs, raws):
                out[key] = _decode_utf8_cstr(raw_txt) if raw_txt is not None else None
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
        return _decode_utf8_cstr(raw_txt)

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
    ) -> tuple[Mapping[int, tuple[int, int, int, int, int, bool, int]], list[str]] | None:
        """Read the flat DataStore node table once and return ``(lazy_nodes, root_context_names)``.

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
        nodes = _LazyNodeTable(node_buf, n_total=n_total, root_idx=hdr.root_idx)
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

    def _try_incremental_node_table(
        self,
        session,
        hdr: DataStoreHeader,
    ) -> tuple[_LazyNodeTable, list[str]] | None:
        """Targeted ``read_batch`` refresh for <= 160 previously visited node indices."""
        if not bool(getattr(session, 'supports_read_batch', False)):
            return None
        indices = getattr(self, '_incr_indices', ())
        if (
            getattr(self, '_incr_key', None) != self._hdr_incr_key(hdr)
            or not indices
            or len(indices) > _INCR_MAX_VISITED
        ):
            return None

        max_chunk = min(int(getattr(session, 'effective_max_read_size', 4096)), 65536)
        max_run_nodes = max(1, max_chunk // _NODE_SIZE)
        runs: list[tuple[int, int]] = []
        start = indices[0]
        count = 1
        for idx in indices[1:]:
            if idx < 0 or idx >= hdr.capacity:
                return None
            if idx == start + count and count < max_run_nodes:
                count += 1
            else:
                runs.append((start, count))
                start = idx
                count = 1
        if start < 0 or start + count > hdr.capacity:
            return None
        runs.append((start, count))

        owner_slot = hdr.real_ds + 0x28
        reqs = [
            (
                hdr.nodes_ptr + st * _NODE_SIZE,
                cnt * _NODE_SIZE,
                owner_slot,
                hdr.nodes_ptr,
                hdr.total_nodes_bytes,
            )
            for st, cnt in runs
        ]
        raws = _exec_read_batch(session, reqs)
        sparse_slots: dict[int, bytes] = {}
        for (st, cnt), raw in zip(runs, raws):
            if raw is None or len(raw) != cnt * _NODE_SIZE:
                return None
            for k in range(cnt):
                sparse_slots[st + k] = raw[k * _NODE_SIZE:(k + 1) * _NODE_SIZE]

        nodes = _LazyNodeTable(
            None,
            n_total=hdr.capacity,
            root_idx=hdr.root_idx,
            sparse_slots=sparse_slots,
        )
        root_sids: list[int] = []
        nodes._miss_raises = True
        try:
            if hdr.root_idx not in nodes:
                return None
            child = nodes[hdr.root_idx][1]
            seen_r: set[int] = set()
            while child != _NONE_IDX and child in nodes and child not in seen_r and len(root_sids) < 128:
                seen_r.add(child)
                root_sids.append(nodes[child][3])
                child = nodes[child][2]
        except _IncrementalMissError:
            return None
        finally:
            nodes._miss_raises = False

        if root_sids:
            self.resolve_symbols(session, hdr, set(root_sids), force=True)

        root_sig = tuple((sid, self._sym_cache.get(sid, '')) for sid in root_sids)
        if root_sig != self._last_root_sig:
            return None

        root_names = [self._sym_cache.get(sid, f'<sym:{sid}>') for sid in root_sids]
        return nodes, root_names

    def _decode_captured_subtrees_impl(
        self,
        session,
        capture: tuple[DataStoreHeader, DataStoreBuildProfile, Mapping[int, tuple[int, int, int, int, int, bool, int]], list[str]],
        specs: list[tuple[str, int, int]] | tuple[tuple[str, int, int], ...],
        *,
        include_extra_roots: tuple[int, int] | None = None,
        extra_root_exclude: set[str] | None = None,
    ) -> tuple[
        list[str],
        dict[str, dict[str, Any]],
        tuple[DataStoreHeader, DataStoreBuildProfile, Mapping[int, tuple[int, int, int, int, int, bool, int]], list[str]],
    ]:
        hdr, profile, nodes, root_names = capture

        def _decode_once(
            cur_nodes: Mapping[int, tuple[int, int, int, int, int, bool, int]],
            cur_root_names: list[str],
        ) -> tuple[list[str], dict[str, dict[str, Any]]]:
            eff_specs: list[tuple[str, int, int]] = list(specs)
            if include_extra_roots is not None:
                ex_depth, ex_props = include_extra_roots
                excluded = set(extra_root_exclude or ())
                for p, _, _ in specs:
                    segs = [seg for seg in p.strip('/').split('/') if seg]
                    if segs:
                        excluded.add(segs[0])
                for rname in cur_root_names:
                    if rname not in excluded:
                        eff_specs.append((f'/{rname}', ex_depth, ex_props))

            resolved_targets: list[tuple[str, int, int]] = []
            val_requests: list[tuple[int, int]] = []
            seen_val_idx: set[int] = set()
            needed_live_syms: set[int] = set()

            for path, max_depth, max_properties in eff_specs:
                target_idx = hdr.root_idx
                for seg in [p for p in path.strip('/').split('/') if p]:
                    child = cur_nodes[target_idx][1]
                    level_children: list[int] = []
                    level_missing: set[int] = set()
                    seen_c: set[int] = set()
                    while child != _NONE_IDX and child in cur_nodes and child not in seen_c:
                        seen_c.add(child)
                        level_children.append(child)
                        csid = cur_nodes[child][3]
                        if csid and csid not in self._sym_cache:
                            level_missing.add(csid)
                        child = cur_nodes[child][2]
                    if level_missing:
                        self.resolve_symbols(session, hdr, level_missing)
                    found_c = None
                    for cid in level_children:
                        if self._sym_cache.get(cur_nodes[cid][3]) == seg:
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
                    if depth > max_depth or idx not in cur_nodes or local_count >= max_properties:
                        return
                    _, fc, _, sid, vp, hv, nt = cur_nodes[idx]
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
                    while c != _NONE_IDX and c in cur_nodes and c not in seen and local_count < max_properties:
                        seen.add(c)
                        collect(c, depth + 1)
                        c = cur_nodes[c][2]

                collect(target_idx, 0)

            if needed_live_syms:
                self.resolve_symbols(session, hdr, needed_live_syms)

            decoded_vals = self._decode_values_batch(session, hdr, profile, val_requests)

            out_trees: dict[str, dict[str, Any]] = {}
            for path, target_idx, max_depth in resolved_targets:
                def build(idx: int, depth: int) -> Any:
                    if depth > max_depth or idx not in cur_nodes:
                        return None
                    _, fc, _, _, _vp, hv, nt = cur_nodes[idx]
                    if nt == 1:
                        return decoded_vals.get(idx) if hv else None
                    res: dict[str, Any] = {}
                    c = fc
                    seen: set[int] = set()
                    while c != _NONE_IDX and c in cur_nodes and c not in seen:
                        seen.add(c)
                        cname = self._sym_cache.get(cur_nodes[c][3], f'<sym:{cur_nodes[c][3]}>')
                        res[cname] = build(c, depth + 1)
                        c = cur_nodes[c][2]
                    return res

                built = build(target_idx, 0)
                out_trees[path] = built if isinstance(built, dict) else {'value': built}

            return cur_root_names, out_trees

        prev_touched: set[int] = set()
        if isinstance(nodes, _LazyNodeTable):
            nodes._miss_raises = True
            try:
                roots, out_trees = _decode_once(nodes, root_names)
            except _IncrementalMissError:
                if nodes._sparse_slots is None:
                    raise
                prev_touched = set(nodes._touched)
                self._incr_key = None
                self._incr_indices = ()
                full = self._capture_node_table(session, hdr)
                if full is None:
                    return [], {}, capture
                full_nodes, full_root_names = full
                capture = (hdr, profile, full_nodes, full_root_names)
                roots, out_trees = _decode_once(full_nodes, full_root_names)
                nodes = full_nodes
            finally:
                if isinstance(nodes, _LazyNodeTable):
                    nodes._miss_raises = False
        else:
            roots, out_trees = _decode_once(nodes, root_names)

        if isinstance(nodes, _LazyNodeTable) and self._header is not None and self._hdr_incr_key(self._header) == self._hdr_incr_key(hdr):
            combined = prev_touched | nodes._touched
            if 0 < len(combined) <= _INCR_MAX_VISITED:
                self._incr_key = self._hdr_incr_key(hdr)
                self._incr_indices = tuple(sorted(combined))
            else:
                self._incr_key = None
                self._incr_indices = ()

        return roots, out_trees, capture

    def decode_captured_subtrees(
        self,
        session,
        capture: tuple[DataStoreHeader, DataStoreBuildProfile, Mapping[int, tuple[int, int, int, int, int, bool, int]], list[str]],
        specs: list[tuple[str, int, int]] | tuple[tuple[str, int, int], ...],
        *,
        include_extra_roots: tuple[int, int] | None = None,
        extra_root_exclude: set[str] | None = None,
    ) -> tuple[list[str], dict[str, dict[str, Any]]]:
        """Decode requested subtrees from an already-captured DataStore node table (zero extra 768KB reads)."""
        roots, out_trees, _ = self._decode_captured_subtrees_impl(
            session,
            capture,
            specs,
            include_extra_roots=include_extra_roots,
            extra_root_exclude=extra_root_exclude,
        )
        return roots, out_trees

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
        tuple[DataStoreHeader, DataStoreBuildProfile, Mapping[int, tuple[int, int, int, int, int, bool, int]], list[str]],
    ] | None:
        """Read the DataStore node table ONCE, decode requested subtrees, and return the reusable capture."""
        prof_pair = self._profile(session, game)
        hdr = self.ensure_header(session, game)
        if hdr is None or prof_pair is None:
            return None
        _, profile = prof_pair

        captured = self._try_incremental_node_table(session, hdr)
        if captured is None:
            captured = self._capture_node_table(session, hdr)
        if captured is None:
            return None
        nodes, root_names = captured
        capture = (hdr, profile, nodes, root_names)
        return self._decode_captured_subtrees_impl(
            session,
            capture,
            specs,
            include_extra_roots=include_extra_roots,
            extra_root_exclude=extra_root_exclude,
        )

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
