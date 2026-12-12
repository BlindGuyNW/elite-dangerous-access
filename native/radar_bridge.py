"""Pure read-only ReadProcessMemory bridge for Elite Dangerous 3D Holographic Radar.

Reads the live-verified ``RadarRenderSystem`` singleton (vtable ``0x54f5c50`` on build
``ed5a8f8c...``):

Pointer chain (live-verified on ``EliteDangerous64.exe`` Odyssey 4.4.2.1):
- ``RadarRenderSystem* sys`` (unique heap singleton matching vtable ``0x54f5c50``)
- ``view_count = *(u64*)(sys + 0x80)``, ``views_arr = *(u64*)(sys + 0x88)``
- ``view = *(u64*)(views_arr + i*8)``
- ``pair_count = *(u64*)(view + 0x48)``, ``pairs_arr = *(u64*)(view + 0x50)``
- ``radar_obj = *(u64*)(pairs_arr + j*16)``, ``radar_inst = *(u64*)(pairs_arr + j*16 + 8)``
- ``visible = *(u8*)(radar_inst + 0x2d0)``

Verified Cobra vector buckets on ``radar_inst`` (24-byte header ``[cap, count, data_ptr]``):
- ``+0x30`` (stride 28, 7 floats ``[r,g,b,a,x,y,z]``): solid cubes (NPC ships stowed, wakes, canisters)
- ``+0x48`` (stride 28, 7 floats): hollow cubes (human CMDR ships stowed)
- ``+0x60`` (stride 28, 7 floats): solid pyramids (NPC ships hardpoints deployed)
- ``+0x78`` (stride 28, 7 floats): hollow pyramids (human CMDR ships hardpoints deployed)
- ``+0x90`` (stride 28, 7 floats): selected/targeted cube
- ``+0xa8`` (stride 28, 7 floats): selected/targeted pyramid
- ``+0xc0`` (stride 32, 8 floats ``[r,g,b,a,x,y,z,radius]``): small icosahedron spheres
- ``+0x1e0`` (stride 32, 8 floats ``[r,g,b,a,x,y,z,radius]``): celestial body spheres (stars/planets, shader 9)
- ``+0x1f8`` (stride 32, 8 floats ``[r,g,b,a,x,y,z,radius]``): hot/hazard celestial spheres (exclusion-zone stars, shader 10)

Verified ship-local radar coordinate axes:
- ``+X`` = Right (``-X`` = Left)
- ``+Y`` = Up (``-Y`` = Down)
- ``+Z`` = Forward (``-Z`` = Rear)
- Outer radar disc rim has horizontal/3D radius ``1.0``.

Zero writes, zero injection, zero OCR; fail-closed on unknown builds or transient pointer races.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import struct
import time
from typing import Any

from elite_access.native_client import NativeReadError
from native.current_menu_probe import number
from native.menu_watch_probe import PacketAnchorChanged
from native.singleton_recipes import KNOWN_SINGLETON_VTABLES_BY_BUILD
from native.radar_fusion import (
    classify_blip_affiliation,
    classify_radar_clock,
    classify_radar_elevation,
)

RADAR_VIEWS_OFFSET = 0x80
VIEW_PAIRS_OFFSET = 0x48
RADAR_INST_READ_SIZE = 0x2E0
RADAR_VISIBLE_OFFSET = 0x2D0

# Blip buckets: (offset, stride, shape, hollow, hardpoints, targeted)
BLIP_BUCKETS: tuple[tuple[int, int, str, bool, bool, bool], ...] = (
    (0x30, 28, 'cube', False, False, False),
    (0x48, 28, 'cube', True, False, False),
    (0x60, 28, 'pyramid', False, True, False),
    (0x78, 28, 'pyramid', True, True, False),
    (0x90, 28, 'cube', False, False, True),
    (0xA8, 28, 'pyramid', False, True, True),
)

# Sphere buckets: (offset, stride, kind, is_hazard)
SPHERE_BUCKETS: tuple[tuple[int, int, str, bool], ...] = (
    (0x1F8, 32, 'hazard_body', True),
    (0x1E0, 32, 'body', False),
    (0xC0, 32, 'small_sphere', False),
)

# Live-verified selection bracket bucket on radar_inst (stride 32: [r, g, b, a, x, y, z, scale]).
# Populated for ANY currently targeted object on radar (ships, cargo canisters, materials, wakes).
RADAR_TARGET_BRACKET_OFFSET = 0x168
RADAR_TARGET_BRACKET_STRIDE = 32

_USER_ADDR_MIN = 0x10000
_USER_ADDR_MAX = 1 << 47
_MAX_VIEWS = 8
_MAX_PAIRS = 8
_MAX_BLIPS_PER_BUCKET = 96
_MAX_SPHERES_PER_BUCKET = 32
_MAX_COORD_ABS = 4.0
_MAX_SPHERE_COORD_ABS = 120.0
_MAX_SPHERE_RADIUS = 50.0
_ESCAPE_AXIS_THRESHOLD = 0.28
_STAR_BEHIND_SAFE_Z = -0.65
_STAR_CLEAR_OF_NOSE_Z = 0.10
_STAR_DEAD_AHEAD_Z = 0.45
_STAR_DEAD_AHEAD_LATERAL = 0.28


def _is_plausible_user_ptr(addr: int) -> bool:
    return type(addr) is int and _USER_ADDR_MIN <= addr < _USER_ADDR_MAX and (addr & 7) == 0


def _finite_coords(x: float, y: float, z: float, *, max_abs: float = _MAX_COORD_ABS) -> bool:
    return (
        math.isfinite(x) and math.isfinite(y) and math.isfinite(z)
        and abs(x) <= max_abs and abs(y) <= max_abs and abs(z) <= max_abs
    )


def _finite_rgba(r: float, g: float, b: float, a: float) -> bool:
    return (
        math.isfinite(r) and math.isfinite(g) and math.isfinite(b) and math.isfinite(a)
        and -0.05 <= r <= 2.5 and -0.05 <= g <= 2.5 and -0.05 <= b <= 2.5 and 0.0 <= a <= 2.5
    )


def compute_star_escape_vector(
    x: float,
    y: float,
    z: float,
) -> tuple[tuple[float, float, float], str, bool]:
    """Compute safe ship-local escape vector ``(er, eu, ef)`` away from a celestial body.

    The star/body sits at ship-local ``(x=Right, y=Up, z=Forward)``.
    Steer toward ``(er, eu)`` to swing the star directly behind the ship (``z <= -0.65``).

    Returns ``(escape_local_ruf, escape_direction_code, behind_safe)``:
    - When the star is already behind the ship (``uz <= -0.65``), returns
      ``((0.0, 0.0, 1.0), 'forward_clear', True)``.
    - When the star is nearly dead ahead (``uz >= 0.45`` and lateral offset ``< 0.28``),
      biases cleanly UP (``(0.0, 1.0, 0.0), 'up', False``) so pitch-up avoids stall.
    - Otherwise returns unit escape direction away from ``(x, y)`` in ship frame.
    """
    if not _finite_coords(x, y, z, max_abs=_MAX_SPHERE_COORD_ABS):
        return ((0.0, 1.0, 0.0), 'up', False)
    dist = math.sqrt(x * x + y * y + z * z)
    if dist < 1e-5:
        # Directly overlapping center -> pitch up immediately.
        return ((0.0, 1.0, 0.0), 'up', False)
    ux = x / dist
    uy = y / dist
    uz = z / dist

    if uz <= _STAR_BEHIND_SAFE_Z:
        return ((0.0, 0.0, 1.0), 'forward_clear', True)

    lat = math.hypot(ux, uy)
    if uz >= _STAR_DEAD_AHEAD_Z and lat < _STAR_DEAD_AHEAD_LATERAL:
        return ((0.0, 1.0, 0.0), 'up', False)

    # Opposite of star's (Right, Up) offset puts the star behind us as we turn toward it.
    er = -ux
    eu = -uy
    ef = max(0.0, -uz)
    if lat > 1e-5:
        # Emphasize lateral/vertical turn vector so pan/pitch clearly guide the turn.
        scale = 1.0 / lat
        er_n = er * scale
        eu_n = eu * scale
    else:
        er_n = 0.0
        eu_n = 1.0

    horiz = 'right' if er_n >= _ESCAPE_AXIS_THRESHOLD else ('left' if er_n <= -_ESCAPE_AXIS_THRESHOLD else None)
    vert = 'up' if eu_n >= _ESCAPE_AXIS_THRESHOLD else ('down' if eu_n <= -_ESCAPE_AXIS_THRESHOLD else None)
    if vert and horiz:
        code = f'{vert}_{horiz}'
    elif vert:
        code = vert
    elif horiz:
        code = horiz
    else:
        code = 'up'
        er_n, eu_n = 0.0, 1.0

    vec_len = math.sqrt(er_n * er_n + eu_n * eu_n + ef * ef)
    if vec_len > 1e-5:
        escape_vec = (er_n / vec_len, eu_n / vec_len, ef / vec_len)
    else:
        escape_vec = (0.0, 1.0, 0.0)
    return (escape_vec, code, False)


def radar_local_to_compass_vector(
    x: float,
    y: float,
    z: float,
    *,
    align_deg: float = 5.0,
) -> tuple[tuple[float, float, float], float, float, float, bool, bool]:
    """Convert ship-local radar ``(x=Right, y=Up, z=Forward)`` to compass ``(vx=Right, vy=Forward, vz=Up)``.

    Returns ``((vx, vy, vz), azimuth_deg, elevation_deg, off_axis_deg, in_front, aligned)``.
    """
    if not _finite_coords(x, y, z, max_abs=_MAX_SPHERE_COORD_ABS):
        return (0.0, 1.0, 0.0), 0.0, 0.0, 0.0, True, False
    mag = math.sqrt(x * x + y * y + z * z)
    if mag < 1e-6:
        return (0.0, 1.0, 0.0), 0.0, 0.0, 0.0, True, True
    vx = x / mag  # +Right
    vy = z / mag  # +Forward
    vz = y / mag  # +Up
    in_front = vy >= 0.0
    azimuth_deg = round(math.degrees(math.atan2(vx, vy)), 2)
    elevation_deg = round(math.degrees(math.asin(max(-1.0, min(1.0, vz)))), 2)
    off_axis_deg = round(math.degrees(math.acos(max(-1.0, min(1.0, vy)))), 2)
    aligned = bool(in_front and off_axis_deg <= align_deg)
    return (round(vx, 4), round(vy, 4), round(vz, 4)), azimuth_deg, elevation_deg, off_axis_deg, in_front, aligned


@dataclass(frozen=True)
class RadarSphere:
    """A 3D spherical body on the ship radar (star, planet, or exclusion sphere)."""

    kind: str  # 'hazard_body', 'body', 'small_sphere'
    is_hazard: bool
    x: float  # +Right
    y: float  # +Up
    z: float  # +Forward
    radius: float
    rgba: tuple[float, float, float, float]
    distance_norm: float
    clock: int
    elevation: str
    escape_local_ruf: tuple[float, float, float]
    escape_direction_code: str
    behind_safe: bool

    @property
    def clear_of_nose(self) -> bool:
        """True once the celestial sphere is at or behind the ship's beam (~84+ deg from nose)."""
        if self.behind_safe:
            return True
        if self.distance_norm <= 1e-5:
            return False
        return (self.z / self.distance_norm) <= _STAR_CLEAR_OF_NOSE_Z

    def to_record(self) -> dict[str, Any]:
        return {
            'kind': self.kind,
            'is_hazard': self.is_hazard,
            'xyz': [round(self.x, 3), round(self.y, 3), round(self.z, 3)],
            'radius': round(self.radius, 3),
            'distance_norm': round(self.distance_norm, 3),
            'clock': self.clock,
            'elevation': self.elevation,
            'escape_direction_code': self.escape_direction_code,
            'behind_safe': self.behind_safe,
            'clear_of_nose': self.clear_of_nose,
        }


@dataclass(frozen=True)
class RadarBlip:
    """A 3D ship/wake/canister contact on the ship radar."""

    shape: str  # 'cube', 'pyramid'
    hollow: bool  # True = human CMDR
    hardpoints: bool
    targeted: bool
    affiliation: str  # 'hostile_red', 'armed_orange', 'neutral_orange', 'ally_green', 'wing_blue', 'object_white', 'unresolved'
    x: float
    y: float
    z: float
    rgba: tuple[float, float, float, float]
    distance_norm: float
    clock: int
    elevation: str
    distance_m: float | None = None
    speed_mps: float | None = None
    closing_speed_mps: float | None = None
    local_xyz_m: tuple[float, float, float] | None = None
    sensor_enriched: bool = False

    def to_record(self) -> dict[str, Any]:
        rec: dict[str, Any] = {
            'shape': self.shape,
            'hollow': self.hollow,
            'hardpoints': self.hardpoints,
            'targeted': self.targeted,
            'affiliation': self.affiliation,
            'xyz': [round(self.x, 3), round(self.y, 3), round(self.z, 3)],
            'distance_norm': round(self.distance_norm, 3),
            'clock': self.clock,
            'elevation': self.elevation,
        }
        if self.distance_m is not None:
            rec['distance_m'] = round(self.distance_m, 1)
        if self.speed_mps is not None:
            rec['speed_mps'] = round(self.speed_mps, 1)
        if self.closing_speed_mps is not None:
            rec['closing_speed_mps'] = round(self.closing_speed_mps, 1)
        if self.sensor_enriched:
            rec['sensor_enriched'] = True
        return rec


@dataclass(frozen=True)
class RadarSnapshot:
    """Immutable pure-RPM snapshot of the ship 3D holographic radar."""

    visible: bool
    spheres: tuple[RadarSphere, ...] = ()
    small_spheres: tuple[RadarSphere, ...] = ()
    blips: tuple[RadarBlip, ...] = ()
    targeted_position: tuple[float, float, float] | None = None
    radar_sys_addr: int = 0
    radar_inst_addr: int = 0
    radar_obj_addr: int = 0
    sensor_enriched: bool = False
    own_speed_mps: float | None = None
    targeted_distance_m: float | None = None
    targeted_closing_speed_mps: float | None = None
    lead_position: tuple[float, float, float] | None = None
    lead_offset_deg: float | None = None
    gimbal_tracking: bool = False

    @property
    def aim_position(self) -> tuple[float, float, float] | None:
        """Best 3D combat aim vector: live predictive lead when finite and in front, else locked target."""
        lp = self.lead_position
        if (
            isinstance(lp, (tuple, list))
            and len(lp) == 3
            and all(not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) for v in lp)
            and float(lp[2]) > 0.0
        ):
            return (float(lp[0]), float(lp[1]), float(lp[2]))
        return self.targeted_position

    @property
    def primary_body(self) -> RadarSphere | None:
        """Return the most threatening celestial body (hazard sphere first, else closest/largest)."""
        if not self.spheres:
            return None
        return min(
            self.spheres,
            key=lambda s: (0 if s.is_hazard else 1, s.distance_norm - min(0.5, s.radius * 0.5), -s.radius),
        )

    @property
    def targeted_blip(self) -> RadarBlip | None:
        for b in self.blips:
            if b.targeted:
                return b
        return None

    def to_record(self) -> dict[str, Any]:
        pb = self.primary_body
        tp = self.targeted_position
        rec: dict[str, Any] = {
            'visible': self.visible,
            'sphere_count': len(self.spheres),
            'small_sphere_count': len(self.small_spheres),
            'blip_count': len(self.blips),
            'primary_body': pb.to_record() if pb is not None else None,
            'targeted_xyz': [round(tp[0], 3), round(tp[1], 3), round(tp[2], 3)] if tp is not None else None,
            'hostile_count': sum(1 for b in self.blips if b.affiliation == 'hostile_red'),
            'armed_count': sum(1 for b in self.blips if b.hardpoints),
            'radar_sys_addr': hex(self.radar_sys_addr) if self.radar_sys_addr else '0x0',
        }
        if self.sensor_enriched:
            rec['sensor_enriched'] = True
        if self.targeted_distance_m is not None:
            rec['targeted_distance_m'] = round(self.targeted_distance_m, 1)
        if self.targeted_closing_speed_mps is not None:
            rec['targeted_closing_speed_mps'] = round(self.targeted_closing_speed_mps, 1)
        if self.own_speed_mps is not None:
            rec['own_speed_mps'] = round(self.own_speed_mps, 1)
        if self.lead_offset_deg is not None:
            rec['lead_offset_deg'] = round(self.lead_offset_deg, 2)
        if self.gimbal_tracking:
            rec['gimbal_tracking'] = True
        return rec


@dataclass
class RadarBridgeCache:
    """Per-process cache for RadarRenderSystem singleton address and scan cooldown."""

    module_base: int | None = None
    radar_vtable_rva: int | None = None
    radar_sys_addr: int | None = None
    xform_type_id: int | None = None
    gunsight_addr: int | None = None
    gunsight_vt: int | None = None
    gunsight_vt_off: int = 0
    gunsight_tree_count: int = 0
    gunsight_cached_nodes: tuple[tuple[int, int], ...] = ()
    gunsight_last_walk_mono: float = -1e9
    gunsight_last_locked_handle: int = 0
    last_scan_mono: float = -1e9
    scan_cooldown_s: float = 3.0
    pid: int | None = None
    creation: str | None = None
    build_id: str | None = None

    def invalidate(self) -> None:
        self.radar_sys_addr = None
        self.gunsight_addr = None
        self.gunsight_vt = None
        self.gunsight_vt_off = 0
        self.gunsight_tree_count = 0
        self.gunsight_cached_nodes = ()
        self.gunsight_last_walk_mono = -1e9
        self.gunsight_last_locked_handle = 0


def _session_identity_matches(session: Any, game: dict[str, Any]) -> tuple[bool, str | None, int | None, str | None]:
    if session is None or not isinstance(game, dict):
        return False, None, None, None
    if getattr(session, 'closed', False) or getattr(session, 'connection_failed', False):
        return False, None, None, None
    if getattr(session, 'packet_id', None) is not None:
        return False, None, None, None
    pid_raw = game.get('pid')
    try:
        pid = number(pid_raw) if pid_raw is not None else None
    except ValueError:
        return False, None, None, None
    creation_raw = game.get('creation')
    if creation_raw is None:
        creation_raw = game.get('creation_filetime')
    creation = str(creation_raw) if creation_raw is not None else None

    s_game = getattr(session, 'game', None)
    if s_game is not None:
        if not isinstance(s_game, dict):
            return False, None, None, None
        s_pid_raw = s_game.get('pid')
        try:
            s_pid = number(s_pid_raw) if s_pid_raw is not None else None
        except ValueError:
            return False, None, None, None
        s_creation_raw = s_game.get('creation')
        if s_creation_raw is None:
            s_creation_raw = s_game.get('creation_filetime')
        s_creation = str(s_creation_raw) if s_creation_raw is not None else None
        if pid is None or creation is None or s_pid != pid or s_creation != creation:
            return False, None, None, None

    s_build = getattr(session, 'build_id', None)
    g_build = game.get('build_id')
    if g_build is not None and s_build is not None and g_build != s_build:
        return False, None, None, None
    build_id = s_build if isinstance(s_build, str) and s_build else (g_build if isinstance(g_build, str) and g_build else None)
    if not build_id:
        return False, None, None, None
    return True, build_id, pid, creation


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


def _parse_radar_inst(
    session,
    radar_inst: int,
    raw: bytes,
    *,
    radar_sys_addr: int,
    radar_obj_addr: int = 0,
) -> RadarSnapshot:
    visible = bool(raw[RADAR_VISIBLE_OFFSET])
    if not visible:
        return RadarSnapshot(
            visible=False,
            radar_sys_addr=radar_sys_addr,
            radar_inst_addr=radar_inst,
            radar_obj_addr=radar_obj_addr,
        )

    spheres: list[RadarSphere] = []
    small_spheres: list[RadarSphere] = []
    for off, stride, kind, is_hazard in SPHERE_BUCKETS:
        _cap, cnt, dptr = struct.unpack_from('<QQQ', raw, off)
        if cnt == 0 or cnt > _MAX_SPHERES_PER_BUCKET or not _is_plausible_user_ptr(dptr):
            continue
        n_bytes = int(cnt) * stride
        bdata = session.read(dptr, n_bytes, radar_inst + off + 16, dptr, n_bytes)
        if len(bdata) < n_bytes:
            continue
        for k in range(int(cnt)):
            r, g, b, a, x, y, z, radius = struct.unpack_from('<8f', bdata, k * stride)
            if not (_finite_rgba(r, g, b, a) and _finite_coords(x, y, z, max_abs=_MAX_SPHERE_COORD_ABS)):
                continue
            if not (math.isfinite(radius) and 0.0 <= radius <= _MAX_SPHERE_RADIUS):
                continue
            dist = math.sqrt(x * x + y * y + z * z)
            esc_vec, esc_code, behind_safe = compute_star_escape_vector(x, y, z)
            entry = RadarSphere(
                kind=kind,
                is_hazard=is_hazard,
                x=float(x),
                y=float(y),
                z=float(z),
                radius=float(radius),
                rgba=(float(r), float(g), float(b), float(a)),
                distance_norm=dist,
                clock=classify_radar_clock(x, z),
                elevation=classify_radar_elevation(x, y, z),
                escape_local_ruf=esc_vec,
                escape_direction_code=esc_code,
                behind_safe=behind_safe,
            )
            if kind == 'small_sphere':
                small_spheres.append(entry)
            else:
                spheres.append(entry)

    blips: list[RadarBlip] = []
    for off, stride, shape, hollow, hardpoints, targeted in BLIP_BUCKETS:
        _cap, cnt, dptr = struct.unpack_from('<QQQ', raw, off)
        if cnt == 0 or cnt > _MAX_BLIPS_PER_BUCKET or not _is_plausible_user_ptr(dptr):
            continue
        n_bytes = int(cnt) * stride
        bdata = session.read(dptr, n_bytes, radar_inst + off + 16, dptr, n_bytes)
        if len(bdata) < n_bytes:
            continue
        for k in range(int(cnt)):
            r, g, b, a, x, y, z = struct.unpack_from('<7f', bdata, k * stride)
            if not (_finite_rgba(r, g, b, a) and _finite_coords(x, y, z)):
                continue
            dist = math.sqrt(x * x + y * y + z * z)
            affil = classify_blip_affiliation(r, g, b, a, hardpoints=hardpoints)
            blips.append(RadarBlip(
                shape=shape,
                hollow=hollow,
                hardpoints=hardpoints,
                targeted=targeted,
                affiliation=affil,
                x=float(x),
                y=float(y),
                z=float(z),
                rgba=(float(r), float(g), float(b), float(a)),
                distance_norm=dist,
                clock=classify_radar_clock(x, z),
                elevation=classify_radar_elevation(x, y, z),
            ))

    targeted_pos: tuple[float, float, float] | None = None
    _tcap, tcnt, tdptr = struct.unpack_from('<QQQ', raw, RADAR_TARGET_BRACKET_OFFSET)
    if 0 < tcnt <= 4 and _is_plausible_user_ptr(tdptr):
        t_bytes = int(tcnt) * RADAR_TARGET_BRACKET_STRIDE
        tdata = session.read(tdptr, t_bytes, radar_inst + RADAR_TARGET_BRACKET_OFFSET + 16, tdptr, t_bytes)
        if len(tdata) >= RADAR_TARGET_BRACKET_STRIDE:
            tr, tg, tb, ta, tx, ty, tz, _tscale = struct.unpack_from('<8f', tdata, 0)
            if _finite_rgba(tr, tg, tb, ta) and _finite_coords(tx, ty, tz):
                targeted_pos = (float(tx), float(ty), float(tz))

    if targeted_pos is not None and blips and not any(b.targeted for b in blips):
        tx, ty, tz = targeted_pos
        best_i = -1
        best_d = 0.08
        for i, b in enumerate(blips):
            d = math.sqrt((b.x - tx) ** 2 + (b.y - ty) ** 2 + (b.z - tz) ** 2)
            if d < best_d:
                best_d = d
                best_i = i
        if best_i >= 0:
            b = blips[best_i]
            blips[best_i] = RadarBlip(
                shape=b.shape,
                hollow=b.hollow,
                hardpoints=b.hardpoints,
                targeted=True,
                affiliation=b.affiliation,
                x=b.x,
                y=b.y,
                z=b.z,
                rgba=b.rgba,
                distance_norm=b.distance_norm,
                clock=b.clock,
                elevation=b.elevation,
            )
    elif targeted_pos is None:
        for b in blips:
            if b.targeted:
                targeted_pos = (b.x, b.y, b.z)
                break

    spheres.sort(key=lambda s: (0 if s.is_hazard else 1, s.distance_norm))
    blips.sort(key=lambda b: (0 if b.targeted else 1, b.distance_norm))
    return RadarSnapshot(
        visible=True,
        spheres=tuple(spheres),
        small_spheres=tuple(small_spheres),
        blips=tuple(blips),
        targeted_position=targeted_pos,
        radar_sys_addr=radar_sys_addr,
        radar_inst_addr=radar_inst,
        radar_obj_addr=radar_obj_addr,
    )


from native.radar_fusion import (  # noqa: E402
    blip_sort_distance,
    enrich_radar_snapshot_with_sensors,
    maybe_enrich_with_sensors as _maybe_enrich_with_sensors,
)


def _read_radar_system(
    session,
    sys_addr: int,
    radar_vt: int,
) -> RadarSnapshot | None:
    fields = session.object_fields(sys_addr, radar_vt, ((RADAR_VIEWS_OFFSET, 16),))
    view_count, views_arr = struct.unpack('<QQ', fields[(RADAR_VIEWS_OFFSET, 16)])
    if view_count == 0 or view_count > _MAX_VIEWS or not _is_plausible_user_ptr(views_arr):
        return RadarSnapshot(visible=False, radar_sys_addr=sys_addr)

    fallback: RadarSnapshot | None = None
    view_bytes = int(view_count) * 8
    vptrs_raw = session.read(views_arr, view_bytes, sys_addr + RADAR_VIEWS_OFFSET + 8, views_arr, view_bytes)
    if len(vptrs_raw) < view_bytes:
        return None
    for i in range(int(view_count)):
        vptr = struct.unpack_from('<Q', vptrs_raw, i * 8)[0]
        if not _is_plausible_user_ptr(vptr):
            continue
        vhdr = session.read(vptr + VIEW_PAIRS_OFFSET, 16, views_arr + i * 8, vptr, VIEW_PAIRS_OFFSET + 16)
        if len(vhdr) < 16:
            continue
        pair_count, pairs_arr = struct.unpack('<QQ', vhdr)
        if pair_count == 0 or pair_count > _MAX_PAIRS or not _is_plausible_user_ptr(pairs_arr):
            continue
        pbytes = int(pair_count) * 16
        praw = session.read(pairs_arr, pbytes, vptr + VIEW_PAIRS_OFFSET + 8, pairs_arr, pbytes)
        if len(praw) < pbytes:
            continue
        for j in range(int(pair_count)):
            robj, rinst = struct.unpack_from('<QQ', praw, j * 16)
            if not _is_plausible_user_ptr(rinst):
                continue
            raw = session.read(rinst, RADAR_INST_READ_SIZE, pairs_arr + j * 16 + 8, rinst, RADAR_INST_READ_SIZE)
            if len(raw) < RADAR_INST_READ_SIZE:
                continue
            snap = _parse_radar_inst(
                session,
                rinst,
                raw,
                radar_sys_addr=sys_addr,
                radar_obj_addr=robj if _is_plausible_user_ptr(robj) else 0,
            )
            if snap.visible:
                return snap
            if fallback is None:
                fallback = snap
    return fallback if fallback is not None else RadarSnapshot(visible=False, radar_sys_addr=sys_addr)


def read_radar_snapshot(
    session,
    *,
    game: dict[str, Any],
    cache: RadarBridgeCache | None = None,
    now_mono: float | None = None,
) -> RadarSnapshot | None:
    """Read live 3D radar spheres and blips purely via ReadProcessMemory.

    Fails closed (returns ``None``) on unknown builds, missing vtable scan support,
    or transient read/anchor errors.
    """
    ok, build_id, pid, creation = _session_identity_matches(session, game)
    if not ok or build_id is None:
        return None
    if not getattr(session, 'supports_vtable_scan', False):
        return None
    vtables = KNOWN_SINGLETON_VTABLES_BY_BUILD.get(build_id)
    if not isinstance(vtables, dict):
        return None
    radar_vt = vtables.get('RadarRenderSystem')
    if not isinstance(radar_vt, int) or radar_vt <= 0:
        return None

    now = time.monotonic() if now_mono is None else float(now_mono)
    state = cache if cache is not None else RadarBridgeCache()
    bid = build_id
    mod_base = getattr(session, 'module_base', None)
    if (
        state.pid != pid
        or state.creation != creation
        or state.build_id != bid
        or state.module_base != mod_base
        or state.radar_vtable_rva != radar_vt
    ):
        state.pid = pid
        state.creation = creation
        state.build_id = bid
        state.module_base = mod_base
        state.radar_vtable_rva = radar_vt
        state.xform_type_id = None
        state.invalidate()
        state.last_scan_mono = -1e9

    if state.radar_sys_addr is None:
        if (now - state.last_scan_mono) < state.scan_cooldown_s:
            return None
        state.last_scan_mono = now
        try:
            hits = session.scan_vtable(radar_vt, max_hits=4, max_ms=3000)
        except (NativeReadError, ValueError):
            return None
        plausible = [h for h in hits if _is_plausible_user_ptr(h)]
        if not plausible:
            return None
        for cand in plausible:
            if getattr(session, 'closed', False) or getattr(session, 'connection_failed', False):
                return None
            if getattr(session, 'packet_id', None) is not None:
                return None
            packet_open = False
            try:
                session.begin(48, 800, fast=True)
                packet_open = True
                snap = _read_radar_system(session, cand, radar_vt)
                if snap is None:
                    continue
                validated = _end_packet(session)
                packet_open = False
                if not validated:
                    continue
                state.radar_sys_addr = cand
                return _maybe_enrich_with_sensors(session, snap, build_id=bid, cache=state)
            except PacketAnchorChanged:
                packet_open = False
                continue
            except (NativeReadError, ValueError, KeyError, struct.error):
                continue
            finally:
                if packet_open:
                    _discard_packet(session)
        return None

    sys_addr = state.radar_sys_addr
    packet_open = False
    try:
        session.begin(48, 800, fast=True)
        packet_open = True
        snap = _read_radar_system(session, sys_addr, radar_vt)
        validated = _end_packet(session)
        packet_open = False
        if not validated:
            return None
        if snap is None:
            state.invalidate()
            return None
        return _maybe_enrich_with_sensors(session, snap, build_id=bid, cache=state)
    except PacketAnchorChanged as exc:
        packet_open = False
        reason = getattr(exc, 'reason', str(exc))
        if any(tok in str(reason) for tok in ('object_vtable_mismatch', 'owner_anchor_mismatch', 'read_failed_or_partial')):
            state.invalidate()
        return None
    except (NativeReadError, ValueError, KeyError, struct.error) as exc:
        msg = str(exc)
        if any(tok in msg for tok in ('object_vtable_mismatch', 'owner_anchor_mismatch', 'read_failed_or_partial', 'range_not_readable')):
            state.invalidate()
        return None
    finally:
        if packet_open:
            _discard_packet(session)
