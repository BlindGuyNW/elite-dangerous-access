"""Always-on 1-hop native reader for active player missions via CharacterMissionsComponent.

Verified on ``EliteDangerous64.exe`` (build ``ed5a8f8c...``) from ``CharacterMissionsComponent``
(``pool_rva=0x5F89BD0``, ``vtable_rva=0x525F768``) and map lookup ``0x20C6A90``:
- Hash map header at instance ``+0xB8``:
  - ``+0xC0``: ``u64 count`` (live active mission count, e.g. ``2/20``)
  - ``+0xC8``: ``u64 capacity`` (power-of-two bucket count)
  - ``+0xD0``: ``u64 buf_ptr`` -> bitset (``((cap >> 3) + 7) & ~7`` bytes) followed by
    ``capacity`` x ``0x30``-byte buckets:
    - ``bucket + 0x00``: ``u64 mission_id``
    - ``bucket + 0x08``: ``CobraRefString*`` parameter blob (``:#key=value:#key=value``
      carrying ``destinationStationSystemName``, ``destinationStationName``, ``reward``/``Reward``,
      ``minorFaction``, ``CommodityName``, ``CommodityQuantity``, ``TargetType``, ``pilotName1``,
      ``factionToKill``, etc.).

Pure read-only ``ModuleWatchSession`` reads only; fail-closed on unknown builds or races.
"""
from __future__ import annotations

import re
import struct
from typing import Any

from elite_access.native_client import NativeReadError
from native.datastore_bridge import _is_plausible_user_ptr, _read_chunked
from native.frontier_tokens import clean_frontier_text
from native.menu_watch_probe import PacketAnchorChanged
from native.ship_state.constants import _rethrow_if_packet_dead
from native.ui_root import CobraComponentPoolSpec, CobraPoolRegistry

from .models import MissionItemView

KNOWN_MISSION_POOLS_BY_BUILD: dict[str, tuple[CobraComponentPoolSpec, ...]] = {
    'ed5a8f8cd10f9a80d3bda5badd7ba1d4fcfc15996c8c7e018852cb170e264b63': (
        CobraComponentPoolSpec('CharacterMissionsComponent', 0x5F89BD0, vtable_rva=0x525F768),
    ),
    'acfbf3b2e497bb93390756dbb8c8e763982a22b14e790574a0f249bb1cbb18fd': (
        CobraComponentPoolSpec('CharacterMissionsComponent', 0x604FCC0, vtable_rva=0x5311370),
    ),
    'ab682e9ac14c595729e260b7ee952b396672b0865a4a841f6782c51ed26d229e': (
        CobraComponentPoolSpec('CharacterMissionsComponent', 0x604FCC0, vtable_rva=0x5311478),
    ),
    'b1e9c86ca6c3d7ea693cc86972562cedd6251702b19d1e1565b37108378ae8ae': (
        CobraComponentPoolSpec('CharacterMissionsComponent', 0x604FCD0, vtable_rva=0x53114E8),
    ),
}

_CMC_MAP_COUNT_OFF = 0xC0
_CMC_MAP_CAP_OFF = 0xC8
_CMC_MAP_BUF_OFF = 0xD0
_CMC_BUCKET_STRIDE = 0x30
_MAX_MISSION_CAP = 256
_MAX_MISSION_PARAMS_BYTES = 960


def _read_exact_cobra_ref_string(session, slot_addr: int, ptr: int, *, max_len: int = _MAX_MISSION_PARAMS_BYTES) -> str:
    """Read exact-length CobraRefString (header first) so long strings never cross page guards."""
    if not _is_plausible_user_ptr(ptr):
        return ''
    try:
        hdr = session.read(ptr, 0x14, slot_addr, ptr, 0x40)
        if len(hdr) < 0x14:
            return ''
        slen, cap = struct.unpack_from('<QQ', hdr, 0)
        if not (0 < slen <= max_len and slen <= cap <= 8192):
            return ''
        raw = session.read(ptr + 0x14, slen, slot_addr, ptr, 0x14 + slen + 0x20)
        if len(raw) >= slen:
            return raw[:slen].decode('utf-8', 'replace').strip()
    except (NativeReadError, PacketAnchorChanged, ValueError) as exc:
        _rethrow_if_packet_dead(session, exc)
    return ''

_RE_SIMPLE_TOKEN = re.compile(r'^\$(?:MissionUtil_FactionTag_)?([A-Za-z0-9_]+?)(?:_Name)?;$')


def parse_mission_param_blob(raw: str) -> dict[str, str]:
    """Parse Frontier's ``:#key=value:#key=value`` mission parameter string into a dict."""
    if not raw:
        return {}
    out: dict[str, str] = {}
    for part in raw.split(':#'):
        if '=' not in part:
            continue
        k, v = part.split('=', 1)
        key = k.strip()
        val = v.replace('\x0e', '').replace('\x0f', '').strip()
        if key:
            out[key] = val
    return out


def _clean_param_token(raw: str) -> str:
    txt = (raw or '').strip()
    if not txt:
        return ''
    m = _RE_SIMPLE_TOKEN.match(txt)
    if m:
        body = m.group(1)
        if body.upper().startswith(('MISSIONUTIL_', 'MISSION_')):
            return ''
        return re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', body.replace('_', ' ')).strip()
    if '$' in txt:
        return clean_frontier_text(txt)
    return clean_frontier_text(txt)


def build_mission_item_from_params(mission_id: int, params: dict[str, str]) -> MissionItemView:
    """Synthesize a clean human-readable ``MissionItemView`` from native mission params."""
    dest_sys = params.get('destinationStationSystemName') or params.get('destinationSystemName') or ''
    dest_stn = params.get('destinationStationName') or ''
    faction = params.get('minorFaction') or params.get('missionGiverFaction') or ''
    reward_raw = params.get('reward') or params.get('Reward') or ''
    reward: int | None = None
    if reward_raw:
        try:
            reward = int(round(float(reward_raw)))
        except ValueError:
            reward = None

    commodity = _clean_param_token(params.get('CommodityName', ''))
    qty = params.get('CommodityQuantity', '').strip()
    target_type = _clean_param_token(params.get('TargetType', ''))
    target_pilot = params.get('pilotName1', '').strip()
    target_faction = params.get('factionToKill', '').strip()

    if commodity:
        name = f'{commodity} x{qty}' if qty else commodity
    elif target_pilot:
        name = f'{target_type}: {target_pilot}' if target_type else target_pilot
    elif target_type and target_faction:
        name = f'{target_type} ({target_faction})'
    elif target_type:
        name = target_type
    elif dest_stn:
        name = dest_stn
    elif dest_sys:
        name = dest_sys
    else:
        name = f'Mission {mission_id}'

    return MissionItemView(
        mission_id=str(mission_id),
        name=name,
        faction=faction,
        destination_system=dest_sys,
        destination_station=dest_stn,
        reward=reward,
        completed=False,
    )


class NativeActiveMissionsReader:
    """1-hop pure read-only reader for ``CharacterMissionsComponent`` active missions."""

    def __init__(
        self,
        pools_by_build: dict[str, tuple[CobraComponentPoolSpec, ...]] | None = None,
    ) -> None:
        self._pools_by_build = (
            pools_by_build if pools_by_build is not None else KNOWN_MISSION_POOLS_BY_BUILD
        )
        self.pool_registry = CobraPoolRegistry(self._pools_by_build)

    def invalidate(self) -> None:
        self.pool_registry.invalidate()

    def read_in_packet(
        self,
        session,
        game: dict[str, Any],
        *,
        build_id: str,
    ) -> tuple[MissionItemView, ...] | None:
        """Read all live active missions from ``CharacterMissionsComponent`` in an open packet."""
        specs = self._pools_by_build.get(build_id)
        if not specs:
            return None
        mb = getattr(session, 'module_base', None)
        if not isinstance(mb, int) or mb <= 0:
            return None
        active = self.pool_registry.resolve_active_components(
            session, game, names=('CharacterMissionsComponent',),
        )
        cmc_inst = active.get('CharacterMissionsComponent')
        if not cmc_inst:
            return None
        sp = specs[0]
        cached = self.pool_registry._slot_cache.get('CharacterMissionsComponent')
        slab = cached[0] if cached is not None else (cmc_inst - sp.instance_offset)
        owner_slot = mb + sp.pool_rva + sp.slab_offset

        try:
            hdr = session.read(
                cmc_inst + _CMC_MAP_COUNT_OFF,
                24,
                owner_slot,
                slab,
                (cmc_inst - slab) + _CMC_MAP_BUF_OFF + 0x40,
            )
            if len(hdr) < 24:
                return None
            count, cap, buf_ptr = struct.unpack('<QQQ', hdr)
            if count == 0:
                return ()
            if (
                count > cap
                or cap < 8
                or cap > _MAX_MISSION_CAP
                or (cap & (cap - 1)) != 0
                or not _is_plausible_user_ptr(buf_ptr)
            ):
                return None
            bitset_bytes = max(8, ((cap >> 3) + 7) & ~7)
            total_bytes = bitset_bytes + cap * _CMC_BUCKET_STRIDE
            raw = _read_chunked(
                session,
                buf_ptr,
                total_bytes,
                cmc_inst + _CMC_MAP_BUF_OFF,
                buf_ptr,
                total_bytes + 0x100,
            )
            if len(raw) < total_bytes:
                return None
        except (NativeReadError, PacketAnchorChanged, ValueError, struct.error) as exc:
            _rethrow_if_packet_dead(session, exc)
            return None

        missions: list[MissionItemView] = []
        for idx in range(cap):
            if not (raw[idx >> 3] & (1 << (idx & 7))):
                continue
            off = bitset_bytes + idx * _CMC_BUCKET_STRIDE
            mid, param_ptr = struct.unpack_from('<QQ', raw, off)
            if mid == 0:
                continue
            blob = ''
            if _is_plausible_user_ptr(param_ptr):
                blob = _read_exact_cobra_ref_string(
                    session,
                    buf_ptr + off + 8,
                    param_ptr,
                    max_len=_MAX_MISSION_PARAMS_BYTES,
                )
            params = parse_mission_param_blob(blob)
            missions.append(build_mission_item_from_params(mid, params))
            if len(missions) >= count:
                break
        missions.sort(key=lambda m: int(m.mission_id) if m.mission_id.isdigit() else 0)
        return tuple(missions)
