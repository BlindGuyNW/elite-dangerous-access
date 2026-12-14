"""Pure read-only Cobra SensorSystem + ECS TransformComponent bridge for Elite Dangerous.

Reads live-verified normal-space sensor contacts directly from ``SensorSystem``
(anchored via ``RadarRenderSystem``'s ``radar_obj - 0x800`` with primary vtable
provenance ``0x5511360`` on verified Odyssey 4.4.2.1 build ``ed5a8f8c...``):

- ``SensorSystem + 0x0F0``: normal-space detected contact hash table
  - ``node + 0x08``: ``EntityHandle`` target (``entity = *(u64*)(handle_obj + 0xC8)``)
  - ``node + 0x14`` (``f32``): exact true meter distance for EVERY contact (including
    untargeted flanking ships, wakes, canisters, nav beacons, and unresolved blips
    beyond radar hologram rim saturation)
  - ``node + 0x1C`` (``u32``): contact visibility/category flags (``0x800`` = hidden)
- ``SensorSystem + 0x3F0``: own-ship ``TransformComponent`` (true ship body frame,
  world position, and 3D linear velocity at ``+0x2B8``)
- ``SensorSystem + 0x480``: ``TargetingSystem`` (exact locked-target ``handle_obj``)
- Contact ``Entity`` (``ent - 0x30``, vtable ``0x512A940``) -> O(1) ECS slot lookup ->
  - ``DynamicTransform`` (vtable ``0x553DAC8``): 4x4 matrix at ``+0x188/+0x278``,
    instant 3D linear velocity (m/s) at ``+0x2B8``
  - ``StaticTransform`` (vtable ``0x553DF60``): world position at ``+0x178``

Zero writes, zero injection, zero OCR; requires fast-packet collector support, bounds
total node visits & reads safely below packet limits, and runs optional gunsight reads
in a separate fast packet after closing ``SensorSystem``.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import struct
import time
from typing import Any

from elite_access.native_client import NativeReadError
from native.menu_watch_probe import PacketAnchorChanged
from native.sensor_recipes import KNOWN_SENSOR_RECIPES_BY_BUILD

_USER_ADDR_MIN = 0x10000
_USER_ADDR_MAX = 1 << 47
_MAX_SENSOR_BUCKETS = 256
_MAX_BUCKET_CHAIN = 24
_MAX_SENSOR_CONTACTS = 64
_MAX_SENSOR_NODES_VISITED = 192
_MAX_PACKET_COMMANDS = 1024
_MAX_PACKET_READ_BUDGET = 860
_MAX_TRANSFORM_PACKET_RETRIES = 4
_MAX_VTABLE_MISMATCH_SKIPS = _MAX_SENSOR_CONTACTS
_MAX_LOCKED_ISOLATED_RETRIES = 3
_NON_ENTITY_XFORM_TTL_S = 8.0
_MAX_NON_ENTITY_XFORM_CACHE = 256
_MAX_COMPONENT_SLOT = 256
_HIDDEN_CONTACT_MASK = 0x800
_MAX_WORLD_COORD_ABS = 1e8
_MAX_SPEED_MPS = 50_000.0
_MAX_DISTANCE_M = 500_000.0


def _is_plausible_user_ptr(addr: int) -> bool:
    return type(addr) is int and _USER_ADDR_MIN <= addr < _USER_ADDR_MAX and (addr & 7) == 0


def _finite_vec3(v: tuple[float, float, float], *, max_abs: float = _MAX_WORLD_COORD_ABS) -> bool:
    return all(math.isfinite(c) and abs(c) <= max_abs for c in v)


def _is_unit_basis_vec(v: tuple[float, float, float]) -> bool:
    if not _finite_vec3(v, max_abs=2.0):
        return False
    norm = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return math.isfinite(norm) and 0.85 <= norm <= 1.15


@dataclass(frozen=True)
class SensorContact:
    """A verified read-only normal-space contact from Cobra ``SensorSystem``."""

    handle_obj: int
    flags: int
    distance_m: float
    is_locked: bool
    is_dynamic: bool
    local_xyz_m: tuple[float, float, float] | None = None
    unit_xyz: tuple[float, float, float] | None = None
    speed_mps: float | None = None
    closing_speed_mps: float | None = None

    def to_record(self) -> dict[str, Any]:
        return {
            'handle_obj': hex(self.handle_obj),
            'flags': hex(self.flags),
            'distance_m': round(self.distance_m, 2),
            'is_locked': self.is_locked,
            'is_dynamic': self.is_dynamic,
            'local_xyz_m': [round(v, 2) for v in self.local_xyz_m] if self.local_xyz_m is not None else None,
            'speed_mps': round(self.speed_mps, 2) if self.speed_mps is not None else None,
            'closing_speed_mps': round(self.closing_speed_mps, 2) if self.closing_speed_mps is not None else None,
        }


@dataclass(frozen=True)
class SensorSnapshot:
    """Immutable read-only snapshot of normal-space ``SensorSystem`` contacts."""

    sensor_addr: int
    own_pos: tuple[float, float, float]
    own_vel: tuple[float, float, float]
    own_speed_mps: float
    locked_handle: int = 0
    contacts: tuple[SensorContact, ...] = ()
    lead_unit_xyz: tuple[float, float, float] | None = None
    lead_distance_m: float | None = None
    lead_offset_deg: float | None = None
    gimbal_tracking: bool = False

    @property
    def locked_contact(self) -> SensorContact | None:
        for c in self.contacts:
            if c.is_locked:
                return c
        return None


def _read_xform_component(
    session: Any,
    xf_ptr: int,
    anchor_slot: int,
    *,
    module_base: int,
    dyn_vt_rva: int,
    static_vt_rva: int,
    static_pos_off: int,
    dyn_vel_off: int,
) -> tuple[str, tuple[float, float, float] | None, tuple[float, float, float], tuple[float, float, float] | None, tuple[float, float, float] | None, tuple[float, float, float] | None]:
    """Read Dynamic or Static TransformComponent.

    Returns ``(kind, pos, vel, right, up, fwd)``.
    """
    head = session.read(xf_ptr, 8, anchor_slot, xf_ptr, 8)
    if len(head) < 8:
        return ('unknown', None, (0.0, 0.0, 0.0), None, None, None)
    vt_rva = struct.unpack_from('<Q', head, 0)[0] - module_base

    if vt_rva == static_vt_rva:
        need = static_pos_off + 12
        sraw = session.read(xf_ptr, need, anchor_slot, xf_ptr, need)
        if len(sraw) < need:
            return ('static', None, (0.0, 0.0, 0.0), None, None, None)
        pos = struct.unpack_from('<3f', sraw, static_pos_off)
        if not _finite_vec3(pos):
            return ('static', None, (0.0, 0.0, 0.0), None, None, None)
        return ('static', pos, (0.0, 0.0, 0.0), None, None, None)

    if vt_rva == dyn_vt_rva:
        need = max(0x418, dyn_vel_off + 12)
        xraw = session.read(xf_ptr, need, anchor_slot, xf_ptr, need)
        if len(xraw) < need:
            return ('dynamic', None, (0.0, 0.0, 0.0), None, None, None)
        if xraw[0x410] != 0:
            mat_off = 0x188
        else:
            r188 = struct.unpack_from('<3f', xraw, 0x188)
            r278 = struct.unpack_from('<3f', xraw, 0x278)
            p278 = struct.unpack_from('<3f', xraw, 0x278 + 0x30)
            n188 = math.sqrt(sum(v * v for v in r188)) if _finite_vec3(r188, max_abs=10.0) else 0.0
            n278 = math.sqrt(sum(v * v for v in r278)) if _finite_vec3(r278, max_abs=10.0) else 0.0
            if abs(n278 - 1.0) < 0.05 and (abs(n188 - 1.0) >= 0.05 or any(abs(v) > 1e-3 for v in p278)):
                mat_off = 0x278
            else:
                mat_off = 0x188
        right = struct.unpack_from('<3f', xraw, mat_off + 0x00)
        up = struct.unpack_from('<3f', xraw, mat_off + 0x10)
        fwd = struct.unpack_from('<3f', xraw, mat_off + 0x20)
        pos = struct.unpack_from('<3f', xraw, mat_off + 0x30)
        vel = struct.unpack_from('<3f', xraw, dyn_vel_off)
        if not (_finite_vec3(pos) and _is_unit_basis_vec(right) and _is_unit_basis_vec(up) and _is_unit_basis_vec(fwd)):
            return ('dynamic', None, (0.0, 0.0, 0.0), None, None, None)
        if not _finite_vec3(vel, max_abs=_MAX_SPEED_MPS):
            vel = (0.0, 0.0, 0.0)
        return ('dynamic', pos, vel, right, up, fwd)

    return ('unknown', None, (0.0, 0.0, 0.0), None, None, None)


def _end_packet(session: Any) -> bool:
    end_fn = getattr(session, 'end_retry', None)
    if not callable(end_fn):
        end_fn = getattr(session, 'end', None)
    if not callable(end_fn):
        return False
    res = end_fn()
    if isinstance(res, dict) and res.get('validated') is not True:
        return False
    return True


def _discard_packet(session: Any) -> None:
    if getattr(session, 'closed', False) or getattr(session, 'connection_failed', False):
        return
    if hasattr(session, 'packet_id') and getattr(session, 'packet_id', None) is None:
        return
    discard = getattr(session, 'discard', None)
    if callable(discard):
        try:
            discard()
        except Exception:
            pass


def _resolve_now_mono(now_mono: float | None) -> float:
    if now_mono is not None and not isinstance(now_mono, bool) and isinstance(now_mono, (int, float)):
        val = float(now_mono)
        if math.isfinite(val):
            return val
    return time.monotonic()


def _cache_epoch(cache: Any) -> tuple[Any, Any, Any]:
    return (
        getattr(cache, 'pid', None),
        getattr(cache, 'creation', None),
        getattr(cache, 'radar_sys_addr', None),
    )


def _sync_non_entity_cache(cache: Any | None, now: float) -> dict[int, float] | None:
    if cache is None:
        return None
    epoch = _cache_epoch(cache)
    ptrs = getattr(cache, '_non_entity_xform_ptrs', None)
    prev_epoch = getattr(cache, '_non_entity_xform_epoch', None)
    if not isinstance(ptrs, dict) or prev_epoch != epoch:
        ptrs = {}
        try:
            setattr(cache, '_non_entity_xform_ptrs', ptrs)
            setattr(cache, '_non_entity_xform_epoch', epoch)
        except AttributeError:
            return None
    else:
        expired = [
            ptr
            for ptr, recorded_at in ptrs.items()
            if not (
                not isinstance(recorded_at, bool)
                and isinstance(recorded_at, (int, float))
                and 0.0 <= (now - float(recorded_at)) < _NON_ENTITY_XFORM_TTL_S
            )
        ]
        for ptr in expired:
            ptrs.pop(ptr, None)
    return ptrs


def _record_non_entity_ptr(ptrs: dict[int, float] | None, base_ptr: int, now: float) -> None:
    if ptrs is None or not _is_plausible_user_ptr(base_ptr):
        return
    if base_ptr not in ptrs and len(ptrs) >= _MAX_NON_ENTITY_XFORM_CACHE:
        expired = [
            ptr
            for ptr, recorded_at in ptrs.items()
            if not (
                not isinstance(recorded_at, bool)
                and isinstance(recorded_at, (int, float))
                and 0.0 <= (now - float(recorded_at)) < _NON_ENTITY_XFORM_TTL_S
            )
        ]
        for ptr in expired:
            ptrs.pop(ptr, None)
        while len(ptrs) >= _MAX_NON_ENTITY_XFORM_CACHE:
            oldest_ptr = min(ptrs, key=lambda p: float(ptrs[p]))
            ptrs.pop(oldest_ptr, None)
    ptrs[base_ptr] = now


def _enrich_contacts_transforms(
    session: Any,
    raw_contacts: list[tuple[int, int, float, bool, int]],
    *,
    module_base: int,
    tid_xform: int,
    ent_vt: int,
    dyn_vt: int,
    static_vt: int,
    static_pos_off: int,
    dyn_vel_off: int,
    own_pos: tuple[float, float, float],
    own_vel: tuple[float, float, float],
    our_right: tuple[float, float, float],
    our_up: tuple[float, float, float],
    our_fwd: tuple[float, float, float],
    cache: Any | None = None,
    now_mono: float | None = None,
) -> dict[int, tuple[bool, float, tuple[float, float, float], tuple[float, float, float], float, float]]:
    """Resolve contact Entity -> TransformComponent in an isolated Phase 2 fast packet.

    Uses collector-valid ``object_fields(base_ptr, ent_vt, ((0x10, 16),))`` followed by
    strictly owner-anchored ``session.read`` calls. Permanent ``object_vtable_mismatch``
    contacts are recorded in a bounded TTL negative cache on ``cache`` (keyed by
    ``(pid, creation, radar_sys_addr)``) so crowded normal-space instances do not
    re-exhaust packet retries at 20 Hz, while transient aborts (e.g. ``unstable_double_read``)
    still permit remaining unlocked contacts to enrich and always preserve an isolated
    locked-target retry fallback.
    """
    now = _resolve_now_mono(now_mono)
    non_entity_ptrs = _sync_non_entity_cache(cache, now)
    candidates = [
        idx
        for idx, item in enumerate(raw_contacts)
        if _is_plausible_user_ptr(item[4]) and (non_entity_ptrs is None or item[4] not in non_entity_ptrs)
    ]
    if not candidates:
        return {}

    sm_off = tid_xform * 16

    def _run_batch(
        indices: list[int],
    ) -> tuple[
        dict[int, tuple[bool, float, tuple[float, float, float], tuple[float, float, float], float, float]] | None,
        int | None,
        str | None,
    ]:
        if getattr(session, 'closed', False) or getattr(session, 'connection_failed', False) or getattr(session, 'packet_id', None) is not None:
            return (None, None, None)
        out: dict[int, tuple[bool, float, tuple[float, float, float], tuple[float, float, float], float, float]] = {}
        packet_open = False
        reads_used = 0
        cur_idx: int | None = None
        try:
            session.begin(_MAX_PACKET_COMMANDS, 1200, fast=True)
            packet_open = True
            for idx in indices:
                if reads_used + 8 >= _MAX_PACKET_READ_BUDGET:
                    break
                cur_idx = idx
                _h, _fl, dist_f14, _lk, base_ptr = raw_contacts[idx]
                reads_used += 2
                efields = session.object_fields(base_ptr, ent_vt, ((0x10, 16),))
                schema_ptr, comp_arr = struct.unpack('<2Q', efields[(0x10, 16)])
                if not (_is_plausible_user_ptr(schema_ptr) and _is_plausible_user_ptr(comp_arr)):
                    continue
                reads_used += 1
                scraw = session.read(schema_ptr, 0x38, base_ptr + 0x10, schema_ptr, 0x38)
                if len(scraw) < 0x38:
                    continue
                slot_map = struct.unpack_from('<Q', scraw, 0x30)[0]
                if not _is_plausible_user_ptr(slot_map):
                    continue
                reads_used += 1
                sl_raw = session.read(
                    slot_map + sm_off,
                    8,
                    schema_ptr + 0x30,
                    slot_map,
                    sm_off + 8,
                )
                if len(sl_raw) < 8:
                    continue
                slot_idx = struct.unpack('<Q', sl_raw)[0]
                if slot_idx >= _MAX_COMPONENT_SLOT:
                    continue
                reads_used += 1
                xf_raw = session.read(
                    comp_arr + slot_idx * 8,
                    8,
                    base_ptr + 0x18,
                    comp_arr,
                    (slot_idx + 1) * 8,
                )
                if len(xf_raw) < 8:
                    continue
                xf_ptr = struct.unpack('<Q', xf_raw)[0]
                if not _is_plausible_user_ptr(xf_ptr):
                    continue
                reads_used += 2
                ckind, cpos, cvel, _r, _u, _f = _read_xform_component(
                    session,
                    xf_ptr,
                    comp_arr + slot_idx * 8,
                    module_base=module_base,
                    dyn_vt_rva=dyn_vt,
                    static_vt_rva=static_vt,
                    static_pos_off=static_pos_off,
                    dyn_vel_off=dyn_vel_off,
                )
                if cpos is None:
                    continue
                dx = cpos[0] - own_pos[0]
                dy = cpos[1] - own_pos[1]
                dz = cpos[2] - own_pos[2]
                lx = dx * our_right[0] + dy * our_right[1] + dz * our_right[2]
                ly = dx * our_up[0] + dy * our_up[1] + dz * our_up[2]
                lz = dx * our_fwd[0] + dy * our_fwd[1] + dz * our_fwd[2]
                d3 = math.sqrt(lx * lx + ly * ly + lz * lz)
                if not (math.isfinite(d3) and d3 > 1e-3):
                    continue
                true_dist_m = d3 if abs(d3 - dist_f14) <= max(50.0, dist_f14 * 0.15) else float(dist_f14)
                is_dynamic = (ckind == 'dynamic')
                speed_mps = math.sqrt(cvel[0] ** 2 + cvel[1] ** 2 + cvel[2] ** 2)
                rvx = cvel[0] - own_vel[0]
                rvy = cvel[1] - own_vel[1]
                rvz = cvel[2] - own_vel[2]
                closing_mps = -((rvx * dx + rvy * dy + rvz * dz) / d3)
                out[idx] = (
                    is_dynamic,
                    true_dist_m,
                    (lx, ly, lz),
                    (lx / d3, ly / d3, lz / d3),
                    speed_mps,
                    closing_mps,
                )
            cur_idx = None
            validated = _end_packet(session)
            packet_open = False
            if not validated:
                return (None, None, None)
            return (out, None, None)
        except PacketAnchorChanged as exc:
            packet_open = False
            reason = getattr(exc, 'reason', None) or 'packet_anchor_changed'
            return (None, cur_idx, reason)
        except (NativeReadError, OSError, RuntimeError, ValueError, KeyError, struct.error):
            return (None, None, None)
        finally:
            if packet_open:
                _discard_packet(session)

    batch_skip: set[int] = set()
    permanent_non_entity_indices: set[int] = set()
    session_non_entity_ptrs: set[int] = set()
    batch_out: dict[int, tuple[bool, float, tuple[float, float, float], tuple[float, float, float], float, float]] = {}
    perm_skips = 0
    transient_attempts = 0

    while True:
        batch_indices = [
            idx
            for idx in candidates
            if idx not in batch_skip and raw_contacts[idx][4] not in session_non_entity_ptrs
        ]
        if not batch_indices:
            break
        res, failed_idx, reason = _run_batch(batch_indices)
        if res is not None:
            batch_out = res
            break
        if reason is None:
            break
        if reason == 'object_vtable_mismatch':
            if failed_idx is None:
                break
            batch_skip.add(failed_idx)
            permanent_non_entity_indices.add(failed_idx)
            failed_ptr = raw_contacts[failed_idx][4]
            session_non_entity_ptrs.add(failed_ptr)
            _record_non_entity_ptr(non_entity_ptrs, failed_ptr, now)
            perm_skips += 1
            if perm_skips >= _MAX_VTABLE_MISMATCH_SKIPS:
                break
        else:
            if failed_idx is not None:
                batch_skip.add(failed_idx)
            transient_attempts += 1
            if transient_attempts >= _MAX_TRANSFORM_PACKET_RETRIES:
                break

    # Always allow an isolated [locked_idx] fallback with bounded transient retries whenever
    # the locked target was not resolved by the batch and was not rejected by object_vtable_mismatch.
    locked_idx = next((idx for idx in candidates if raw_contacts[idx][3]), None)
    if (
        locked_idx is not None
        and locked_idx not in batch_out
        and locked_idx not in permanent_non_entity_indices
        and raw_contacts[locked_idx][4] not in session_non_entity_ptrs
    ):
        for _locked_attempt in range(_MAX_LOCKED_ISOLATED_RETRIES):
            l_res, _l_failed, l_reason = _run_batch([locked_idx])
            if l_res is not None:
                batch_out.update(l_res)
                break
            if l_reason is None:
                break
            if l_reason == 'object_vtable_mismatch':
                permanent_non_entity_indices.add(locked_idx)
                failed_ptr = raw_contacts[locked_idx][4]
                session_non_entity_ptrs.add(failed_ptr)
                _record_non_entity_ptr(non_entity_ptrs, failed_ptr, now)
                break
    return batch_out


def read_sensor_snapshot(
    session: Any,
    *,
    radar_obj_addr: int,
    build_id: str | None,
    cache: Any | None = None,
    now_mono: float | None = None,
) -> SensorSnapshot | None:
    """Read normal-space ``SensorSystem`` contacts using pure RPM.

    Returns ``None`` cleanly (fail-closed) if ``build_id`` is unverified,
    ``supports_fast_packet`` is absent, ``radar_obj_addr`` is invalid, or any
    transient pointer/packet check fails.
    """
    if session is None or not build_id or not _is_plausible_user_ptr(radar_obj_addr):
        return None
    recipe = KNOWN_SENSOR_RECIPES_BY_BUILD.get(build_id)
    if not recipe:
        return None
    if getattr(session, 'closed', False) or getattr(session, 'connection_failed', False):
        return None
    if getattr(session, 'packet_id', None) is not None:
        return None
    if not getattr(session, 'supports_fast_packet', False):
        return None
    if not callable(getattr(session, 'module_read', None)):
        return None

    module_base = getattr(session, 'module_base', None)
    if not isinstance(module_base, int) or module_base <= 0:
        return None

    ss_base = radar_obj_addr - recipe['radar_obj_to_sensor_offset']
    if not _is_plausible_user_ptr(ss_base):
        return None

    sensor_vt = recipe['sensor_vtable_rva']
    hash_off = recipe['contacts_hash_offset']
    own_xf_off = recipe['own_xform_offset']
    targ_off = recipe['targeting_offset']
    ent_vt = recipe['entity_vtable_rva']
    h_ent_off = recipe['entity_handle_ent_offset']
    ent_base_delta = recipe['entity_interface_to_base_offset']
    tid_rva = recipe['xform_type_id_rva']
    dyn_vt = recipe['xform_dynamic_vtable_rva']
    static_vt = recipe['xform_static_vtable_rva']
    static_pos_off = recipe['xform_static_pos_offset']
    dyn_vel_off = recipe['xform_dyn_vel_offset']
    t_mode_off = recipe['targeting_mode_offset']
    t_h1_off = recipe['targeting_handle1_offset']
    t_h2_off = recipe['targeting_handle2_offset']

    cache_matches_build = (
        cache is not None
        and getattr(cache, 'build_id', None) in (None, build_id)
    )

    own_pos: tuple[float, float, float] | None = None
    own_vel: tuple[float, float, float] = (0.0, 0.0, 0.0)
    our_right: tuple[float, float, float] | None = None
    our_up: tuple[float, float, float] | None = None
    our_fwd: tuple[float, float, float] | None = None
    own_speed = 0.0
    locked_handle = 0
    raw_contacts: list[tuple[int, int, float, bool, int]] = []

    packet_open = False
    reads_used = 0
    try:
        session.begin(_MAX_PACKET_COMMANDS, 1500, fast=True)
        packet_open = True

        # 1) Resolve TransformComponent ECS type_id (constant per process lifetime)
        tid_xform = getattr(cache, 'xform_type_id', None) if cache_matches_build else None
        if not isinstance(tid_xform, int) or tid_xform <= 0 or tid_xform > 65535:
            reads_used += 1
            tid_raw = session.module_read(tid_rva, 4)
            if len(tid_raw) < 4:
                return None
            tid_xform = struct.unpack('<I', tid_raw)[0]
            if tid_xform == 0 or tid_xform > 65535:
                return None
            if cache_matches_build and hasattr(cache, 'xform_type_id'):
                cache.xform_type_id = tid_xform

        # 2) Validate SensorSystem vtable & read hash header, own_xform, targeting_if
        reads_used += 4
        ss_fields = session.object_fields(
            ss_base,
            sensor_vt,
            ((hash_off, 16), (own_xf_off, 8), (targ_off, 8)),
        )
        buckets_ptr, num_buckets = struct.unpack('<2Q', ss_fields[(hash_off, 16)])
        own_xf_ptr = struct.unpack('<Q', ss_fields[(own_xf_off, 8)])[0]
        targ_if = struct.unpack('<Q', ss_fields[(targ_off, 8)])[0]

        if not _is_plausible_user_ptr(own_xf_ptr):
            return None

        reads_used += 2
        own_kind, own_pos, own_vel, our_right, our_up, our_fwd = _read_xform_component(
            session,
            own_xf_ptr,
            ss_base + own_xf_off,
            module_base=module_base,
            dyn_vt_rva=dyn_vt,
            static_vt_rva=static_vt,
            static_pos_off=static_pos_off,
            dyn_vel_off=dyn_vel_off,
        )
        if own_kind != 'dynamic' or own_pos is None or our_right is None or our_up is None or our_fwd is None:
            return None

        own_speed = math.sqrt(own_vel[0] ** 2 + own_vel[1] ** 2 + own_vel[2] ** 2)

        # 3) Read locked target handle from TargetingSystem
        if _is_plausible_user_ptr(targ_if):
            t_need = max(t_mode_off + 4, t_h1_off + 8, t_h2_off + 8)
            reads_used += 1
            traw = session.read(targ_if, t_need, ss_base + targ_off, targ_if, t_need)
            if len(traw) >= t_need:
                t_mode = struct.unpack_from('<I', traw, t_mode_off)[0]
                if t_mode == 1:
                    cand = struct.unpack_from('<Q', traw, t_h1_off)[0]
                    if _is_plausible_user_ptr(cand):
                        locked_handle = cand
                elif t_mode == 2:
                    cand = struct.unpack_from('<Q', traw, t_h2_off)[0]
                    if _is_plausible_user_ptr(cand):
                        locked_handle = cand

        # 4) Walk SensorSystem +0x0F0 normal-space contact hash table with strict node & command budgets.
        # Only strictly owner-anchored reads occur inside Phase 1 (zero speculative object_fields).
        if _is_plausible_user_ptr(buckets_ptr) and 0 < num_buckets <= _MAX_SENSOR_BUCKETS:
            reads_used += 1
            braw = session.read(
                buckets_ptr,
                int(num_buckets) * 8,
                ss_base + hash_off,
                buckets_ptr,
                int(num_buckets) * 8,
            )
            if len(braw) >= int(num_buckets) * 8:
                seen_nodes: set[int] = set()
                budget_hit = False
                for bi in range(int(num_buckets)):
                    if budget_hit or len(raw_contacts) >= _MAX_SENSOR_CONTACTS or len(seen_nodes) >= _MAX_SENSOR_NODES_VISITED:
                        break
                    baddr = buckets_ptr + bi * 8
                    node = struct.unpack_from('<Q', braw, bi * 8)[0]
                    src_slot = baddr
                    steps = 0
                    while _is_plausible_user_ptr(node) and node != baddr and steps < _MAX_BUCKET_CHAIN:
                        if (
                            node in seen_nodes
                            or len(raw_contacts) >= _MAX_SENSOR_CONTACTS
                            or len(seen_nodes) >= _MAX_SENSOR_NODES_VISITED
                            or reads_used + 3 >= _MAX_PACKET_READ_BUDGET
                        ):
                            if reads_used + 3 >= _MAX_PACKET_READ_BUDGET:
                                budget_hit = True
                            break
                        seen_nodes.add(node)
                        steps += 1
                        reads_used += 1
                        nraw = session.read(node, 0x24, src_slot, node, 0x24)
                        if len(nraw) < 0x24:
                            break
                        nxt = struct.unpack_from('<Q', nraw, 0x00)[0]
                        handle_obj = struct.unpack_from('<Q', nraw, 0x08)[0]
                        dist_f14 = struct.unpack_from('<f', nraw, 0x14)[0]
                        flags = struct.unpack_from('<I', nraw, 0x1C)[0]
                        src_slot = node
                        node = nxt

                        if (flags & _HIDDEN_CONTACT_MASK) != 0:
                            continue
                        if not _is_plausible_user_ptr(handle_obj):
                            continue
                        if not (math.isfinite(dist_f14) and 0.0 <= dist_f14 <= _MAX_DISTANCE_M):
                            continue

                        is_locked = (locked_handle != 0 and handle_obj == locked_handle)
                        base_ptr = 0
                        h_need = h_ent_off + 8
                        reads_used += 1
                        hraw = session.read(handle_obj, h_need, src_slot + 0x08, handle_obj, h_need)
                        if len(hraw) >= h_need:
                            ent_ptr = struct.unpack_from('<Q', hraw, h_ent_off)[0]
                            if _is_plausible_user_ptr(ent_ptr):
                                cand_base = ent_ptr - ent_base_delta
                                if _is_plausible_user_ptr(cand_base):
                                    base_ptr = cand_base

                        raw_contacts.append((handle_obj, flags, float(dist_f14), is_locked, base_ptr))

        validated = _end_packet(session)
        packet_open = False
        if not validated:
            return None
    except PacketAnchorChanged:
        packet_open = False
        return None
    except (NativeReadError, OSError, RuntimeError, ValueError, KeyError, struct.error):
        return None
    finally:
        if packet_open:
            _discard_packet(session)

    # 5) Phase 2: Resolve contact Entity -> TransformComponent in an isolated fast packet
    # using collector-valid object_fields(base_ptr, ent_vt, ...) after Phase 1 has validated.
    now = _resolve_now_mono(now_mono)
    enriched_map = _enrich_contacts_transforms(
        session,
        raw_contacts,
        module_base=module_base,
        tid_xform=tid_xform,
        ent_vt=ent_vt,
        dyn_vt=dyn_vt,
        static_vt=static_vt,
        static_pos_off=static_pos_off,
        dyn_vel_off=dyn_vel_off,
        own_pos=own_pos,
        own_vel=own_vel,
        our_right=our_right,
        our_up=our_up,
        our_fwd=our_fwd,
        cache=cache if cache_matches_build else None,
        now_mono=now,
    )
    contacts: list[SensorContact] = []
    for idx, (handle_obj, flags, dist_f14, is_locked, _base_ptr) in enumerate(raw_contacts):
        info = enriched_map.get(idx)
        if info is not None:
            is_dynamic, true_dist_m, local_xyz_m, unit_xyz, speed_mps, closing_mps = info
        else:
            is_dynamic = False
            true_dist_m = dist_f14
            local_xyz_m = None
            unit_xyz = None
            speed_mps = None
            closing_mps = None
        contacts.append(SensorContact(
            handle_obj=handle_obj,
            flags=flags,
            distance_m=true_dist_m,
            is_locked=is_locked,
            is_dynamic=is_dynamic,
            local_xyz_m=local_xyz_m,
            unit_xyz=unit_xyz,
            speed_mps=speed_mps,
            closing_speed_mps=closing_mps,
        ))

    # 6) Phase 3: Optionally read CockpitGunsightComponent in its OWN separate fast packet AFTER
    # SensorSystem and contact transforms close so any stale gunsight pointer never invalidates them.
    lead_unit_xyz: tuple[float, float, float] | None = None
    lead_distance_m: float | None = None
    lead_offset_deg: float | None = None
    gimbal_tracking = False
    locked_c = next((c for c in contacts if c.is_locked), None)
    if (
        locked_c is not None
        and locked_c.unit_xyz is not None
        and 'gunsight_pool_rva' in recipe
        and own_pos is not None
        and our_right is not None
        and our_up is not None
        and our_fwd is not None
    ):
        try:
            from native.gunsight_bridge import read_gunsight_snapshot

            gs = read_gunsight_snapshot(
                session,
                module_base=module_base,
                recipe=recipe,
                own_pos=own_pos,
                our_right=our_right,
                our_up=our_up,
                our_fwd=our_fwd,
                target_unit_xyz=locked_c.unit_xyz,
                target_distance_m=locked_c.distance_m,
                locked_handle=locked_handle,
                target_is_dynamic=locked_c.is_dynamic,
                cache=cache if cache_matches_build else None,
            )
            if gs is not None:
                lead_unit_xyz = gs.lead_unit_xyz
                lead_distance_m = gs.lead_distance_m
                lead_offset_deg = gs.lead_offset_deg
                gimbal_tracking = bool(gs.gimbal_tracking)
        except Exception:
            pass

    return SensorSnapshot(
        sensor_addr=ss_base,
        own_pos=own_pos,
        own_vel=own_vel,
        own_speed_mps=own_speed,
        locked_handle=locked_handle,
        contacts=tuple(contacts),
        lead_unit_xyz=lead_unit_xyz,
        lead_distance_m=lead_distance_m,
        lead_offset_deg=lead_offset_deg,
        gimbal_tracking=gimbal_tracking,
    )
