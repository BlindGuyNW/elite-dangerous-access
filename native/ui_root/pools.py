"""Universal 1-hop Cobra .data component pool resolver."""
from __future__ import annotations

import struct
from typing import Any

from elite_access.native_client import NativeReadError
from native.datastore_bridge import _is_plausible_user_ptr, _packet_invalidated, _read_chunked
from native.menu_watch_probe import PacketAnchorChanged
from .views import CobraComponentPoolSpec, KNOWN_UI_COMPONENT_POOLS_BY_BUILD


_SLAB_SIZE_HDR_OFFSET = 0x48
_MIN_SLAB_SCAN_BYTES = 0x1000
_MAX_SLAB_SCAN_BYTES = 0x10000
_COMP_ENTITY_OFFSET = 0x38


class CobraPoolRegistry:
    """Batched 1-hop read-only resolver for Cobra Engine C++ component pools (multi-slot safe)."""

    def __init__(
        self,
        pools_by_build: dict[str, tuple[CobraComponentPoolSpec, ...]] | None = None,
    ) -> None:
        self._pools_by_build = (
            pools_by_build if pools_by_build is not None else KNOWN_UI_COMPONENT_POOLS_BY_BUILD
        )
        # name -> (slab_addr, offset, entity_matched_flag)
        self._slot_cache: dict[str, tuple[int, int, bool]] = {}

    def invalidate(self) -> None:
        self._slot_cache.clear()

    @staticmethod
    def _read_slab_size(session, mb: int, sp: CobraComponentPoolSpec, slab: int) -> int:
        try:
            hdr = session.read(slab, 0x50, mb + sp.pool_rva + sp.slab_offset, slab, 0x200)
            if len(hdr) >= 0x50:
                raw_sz = struct.unpack_from('<Q', hdr, _SLAB_SIZE_HDR_OFFSET)[0]
                if _MIN_SLAB_SCAN_BYTES <= raw_sz <= _MAX_SLAB_SCAN_BYTES:
                    return int(raw_sz)
        except PacketAnchorChanged:
            if _packet_invalidated(session):
                raise
        except (NativeReadError, ValueError, struct.error):
            if getattr(session, 'connection_failed', False):
                raise
        return _MAX_SLAB_SCAN_BYTES

    def resolve_active_components(
        self,
        session,
        game: dict[str, Any],
        *,
        names: tuple[str, ...] | None = None,
        preferred_entity: int | None = None,
    ) -> dict[str, int]:
        """Return ``{component_name: instance_addr}`` for active live component slabs.

        Uses an O(1) cached-slot fast path and falls back to a bounded single-read
        multi-slot slab scan when slot 0 has been returned to the Cobra freelist
        after a star-system transition. Fail-closed on unknown builds or read errors.
        """
        s_bid = getattr(session, 'build_id', None)
        g_bid = game.get('build_id') if isinstance(game, dict) else None
        if isinstance(s_bid, str) and s_bid and isinstance(g_bid, str) and g_bid and s_bid != g_bid:
            return {}
        build_id = s_bid or g_bid
        mb = getattr(session, 'module_base', None)
        if not isinstance(build_id, str) or not isinstance(mb, int) or mb <= 0:
            return {}
        specs = self._pools_by_build.get(build_id)
        if not specs:
            return {}
        if names is not None:
            wanted = set(names)
            specs = tuple(sp for sp in specs if sp.name in wanted)
            if not specs:
                return {}
        try:
            reqs = [(sp.pool_rva + sp.slab_offset, 8) for sp in specs]
            blobs = session.module_batch(reqs)
        except PacketAnchorChanged:
            if _packet_invalidated(session):
                raise
            return {}
        except (NativeReadError, ValueError, struct.error):
            if getattr(session, 'connection_failed', False):
                raise
            return {}
        active: dict[str, int] = {}
        for sp, raw in zip(specs, blobs):
            if len(raw) != 8:
                continue
            slab = struct.unpack('<Q', raw)[0]
            if not _is_plausible_user_ptr(slab):
                continue
            owner_slot = mb + sp.pool_rva + sp.slab_offset
            if sp.vtable_rva is None:
                active[sp.name] = slab + sp.instance_offset
                continue

            expected_vt = mb + sp.vtable_rva
            cached = self._slot_cache.get(sp.name)
            fast_off = cached[1] if (cached is not None and cached[0] == slab) else sp.instance_offset
            cached_fallback_ok = cached is not None and cached[0] == slab and not cached[2]
            read_sz = 0x40 if preferred_entity else 8
            try:
                vt_raw = session.read(slab + fast_off, read_sz, owner_slot, slab, fast_off + read_sz + 0x200)
                if len(vt_raw) >= read_sz and struct.unpack_from('<Q', vt_raw, 0)[0] == expected_vt:
                    ent_ok = (
                        not preferred_entity
                        or struct.unpack_from('<Q', vt_raw, _COMP_ENTITY_OFFSET)[0] == preferred_entity
                    )
                    if ent_ok or cached_fallback_ok:
                        self._slot_cache[sp.name] = (slab, fast_off, ent_ok)
                        active[sp.name] = slab + fast_off
                        continue
            except PacketAnchorChanged:
                if _packet_invalidated(session):
                    raise
            except (NativeReadError, ValueError, struct.error):
                if getattr(session, 'connection_failed', False):
                    raise

            # Multi-slot re-lock: scan the slab (4KB..64KB) for live vtable instances
            slab_sz = self._read_slab_size(session, mb, sp, slab)
            try:
                slab_buf = _read_chunked(session, slab, slab_sz, owner_slot, slab, slab_sz + 0x200)
            except PacketAnchorChanged:
                if _packet_invalidated(session):
                    raise
                continue
            except (NativeReadError, ValueError, struct.error):
                if getattr(session, 'connection_failed', False):
                    raise
                continue
            first_match: int | None = None
            ent_match: int | None = None
            limit = len(slab_buf) - 0x40
            for off in range(sp.instance_offset, max(sp.instance_offset, limit + 1), 8):
                if struct.unpack_from('<Q', slab_buf, off)[0] != expected_vt:
                    continue
                if first_match is None:
                    first_match = off
                if preferred_entity:
                    if struct.unpack_from('<Q', slab_buf, off + _COMP_ENTITY_OFFSET)[0] == preferred_entity:
                        ent_match = off
                        break
                else:
                    break
            chosen_off = ent_match if ent_match is not None else first_match
            if chosen_off is not None:
                self._slot_cache[sp.name] = (slab, chosen_off, (ent_match is not None) or (not preferred_entity))
                active[sp.name] = slab + chosen_off
        return active
