"""Pure read-only ReadProcessMemory bridge for Elite Dangerous StatusManager.

Reads Frontier's live in-memory ``StatusManager`` singleton directly via a 1-hop
``.data`` pool pointer, bypassing the game's hardcoded 1.0-second ``Status.json``
disk-write throttle (``RVA 0x4DE165C = 1.0f`` in ``StatusManager::Update``).

Verified layout on ``EliteDangerous64.exe`` (build ``ed5a8f8c...``):
- 1-hop ``.data`` anchor: ``slab = *(u64*)(module_base + 0x5FACE70)``,
  ``status_mgr = slab + 0x80``, verified by ``*(u64*)(status_mgr) == module_base + 0x533AEF0``.
- Fields (live current state updated every simulation tick before disk serialization):
  - ``+0x088``: ``f32`` disk throttle elapsed seconds
  - ``+0x08C``: ``u8`` dirty flag
  - ``+0x098..+0x0B7``: 32 x ``u8`` booleans packed into ``Flags`` (bits 0..31)
  - ``+0x0B8..+0x0CF``: 24 x ``u8`` booleans packed into ``Flags2`` (bits 0..23)
  - ``+0x0D0``: ``i32`` ``FireGroup``
  - ``+0x0D4, +0x0D8, +0x0DC``: 3 x ``i32`` ``Pips`` ``[SYS, ENG, WEP]``
  - ``+0x0E0``: ``i32`` ``GuiFocus``
  - ``+0x100``: ``i64`` ``Balance``
  - ``+0x108``: ``f32`` ``Latitude``, ``+0x10C``: ``f32`` ``Longitude``
  - ``+0x114``: ``f32`` ``PlanetRadius``
  - ``+0x118``: ``f32`` ``FuelMain``, ``+0x11C``: ``f32`` ``FuelReservoir``
  - ``+0x120``: ``f32`` ``Cargo``
  - ``+0x124``: ``f32`` ``Gravity``, ``+0x128``: ``f32`` ``Oxygen``, ``+0x12C``: ``f32`` ``Health``, ``+0x130``: ``f32`` ``Temperature``
  - ``+0x134``: ``i32`` ``Altitude``, ``+0x138``: ``i32`` ``Heading``, ``+0x13C``: ``i32`` ``LegalState`` enum

Zero writes, zero injection, zero OCR; fail-closed on unknown builds or races.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import struct
from typing import Any

from elite_access.native_client import NativeReadError
from native.datastore_bridge import _is_plausible_user_ptr, _packet_invalidated, _read_chunked
from native.menu_watch_probe import PacketAnchorChanged

LEGAL_STATE_NAMES: dict[int, str] = {
    0: 'Clean',
    1: 'IllegalCargo',
    2: 'Speeding',
    3: 'Wanted',
    4: 'Hostile',
    5: 'PassengerWanted',
    6: 'Warrant',
    7: 'Thargoid',
    8: 'Allied',
}


@dataclass(frozen=True)
class StatusManagerBuildProfile:
    pool_slab_rva: int
    slab_instance_offset: int
    vtable_rva: int


KNOWN_STATUS_PROFILES_BY_BUILD: dict[str, StatusManagerBuildProfile] = {
    'ed5a8f8cd10f9a80d3bda5badd7ba1d4fcfc15996c8c7e018852cb170e264b63': StatusManagerBuildProfile(
        pool_slab_rva=0x5FACE70,
        slab_instance_offset=0x80,
        vtable_rva=0x533AEF0,
    ),
    'acfbf3b2e497bb93390756dbb8c8e763982a22b14e790574a0f249bb1cbb18fd': StatusManagerBuildProfile(
        pool_slab_rva=0x6073100,
        slab_instance_offset=0x80,
        vtable_rva=0x53EDE80,
    ),
    'ab682e9ac14c595729e260b7ee952b396672b0865a4a841f6782c51ed26d229e': StatusManagerBuildProfile(
        pool_slab_rva=0x6073100,
        slab_instance_offset=0x80,
        vtable_rva=0x53EE0C0,
    ),
    'b1e9c86ca6c3d7ea693cc86972562cedd6251702b19d1e1565b37108378ae8ae': StatusManagerBuildProfile(
        pool_slab_rva=0x6073110,
        slab_instance_offset=0x80,
        vtable_rva=0x53EE170,
    ),
}


@dataclass(frozen=True)
class LiveStatusSnapshot:
    flags: int
    flags2: int
    fire_group: int
    pips: tuple[int, int, int]
    gui_focus: int
    balance: int
    fuel_main: float
    fuel_reservoir: float
    cargo: float
    latitude: float | None
    longitude: float | None
    heading: int
    altitude: int
    planet_radius: float
    legal_state: str | None
    disk_throttle_elapsed_s: float
    dirty: bool
    status_mgr_addr: int
    oxygen: float | None = None
    health: float | None = None

    @property
    def is_transient_zero_frame(self) -> bool:
        """True when ExternalToolsDataStore/StatusManager is transiently zeroed mid-spawn.

        During SupercruiseExit / FSDJump instance transitions, Frontier's live StatusManager
        briefly holds InMainShip (bit 24) with pips=(0, 0, 0) and fuel=(0.0, 0.0) for ~200-300ms
        before the normal-space ship finishes spawning. A live spawned ship always has non-zero
        distributor pips or non-zero fuel.
        """
        in_main_ship = bool(self.flags & (1 << 24))
        docked_or_landed = bool(self.flags & ((1 << 0) | (1 << 1)))
        return bool(
            in_main_ship
            and not docked_or_landed
            and self.pips == (0, 0, 0)
            and self.fuel_main <= 0.0
            and self.fuel_reservoir <= 0.0
        )

    def to_status_dict(self) -> dict[str, Any]:
        """Return a Status.json-compatible dictionary directly from live RAM."""
        out: dict[str, Any] = {
            'event': 'Status',
            'Flags': self.flags,
            'Flags2': self.flags2,
            'Pips': list(self.pips),
            'FireGroup': self.fire_group,
            'GuiFocus': self.gui_focus,
            'Fuel': {
                'FuelMain': round(self.fuel_main, 6),
                'FuelReservoir': round(self.fuel_reservoir, 6),
            },
            'Cargo': round(self.cargo, 6),
            'Balance': self.balance,
        }
        if self.legal_state is not None:
            out['LegalState'] = self.legal_state
        if bool(self.flags2 & 1):
            if self.oxygen is not None and math.isfinite(self.oxygen) and 0.0 <= self.oxygen <= 1.0:
                out['Oxygen'] = round(self.oxygen, 6)
            if self.health is not None and math.isfinite(self.health) and 0.0 <= self.health <= 1.0:
                out['Health'] = round(self.health, 6)
        has_lat_lon = bool(self.flags & (1 << 21))
        if has_lat_lon and self.latitude is not None and self.longitude is not None:
            out['Latitude'] = self.latitude
            out['Longitude'] = self.longitude
            out['Heading'] = self.heading
            out['Altitude'] = self.altitude
            if self.planet_radius > 0.0:
                out['PlanetRadius'] = self.planet_radius
        return out


class NativeStatusBridge:
    """Cached, 1-hop pure read-only reader for live ExternalToolsDataStore / StatusManager RAM."""

    ETDS_SUBSYSTEM_OFFSETS: dict[str, int] = {
        'telemetry_service': 0x208,
        'journal_logging': 0x218,
        'operations_scenario': 0x228,
        'player_manager': 0x230,
        'wing_manager': 0x248,
        'micro_resource_manager': 0x258,
        'game_telemetry': 0x268,
        'cargo_bay': 0x280,
        'defence_system': 0x2B0,
        'docking': 0x2C8,
        'fuel_scoop': 0x2E0,
        'fuel_manager': 0x2F8,
        'heat_manager': 0x310,
        'energy_manager': 0x358,
        'ship_control': 0x388,
        'hyperdrive': 0x3A0,
        'altitude': 0x3E8,
        'planet_proximity': 0x400,
        'night_vision': 0x418,
        'taxi': 0x430,
        'planet_gravity': 0x448,
        'location_targeting': 0x4A8,
        'vessel_ownership': 0x4D8,
        'auto_cruise': 0x508,
        'vessel_info': 0x520,
        'ui_module_manager': 0x550,
        'orbital_hud': 0x580,
        'npc_crew': 0x5E8,
    }

    def __init__(self) -> None:
        self._cached_ident: tuple[str, int, str, int] | None = None
        self._slab_base: int = 0
        self._status_mgr: int = 0
        self._profile: StatusManagerBuildProfile | None = None

    def invalidate(self) -> None:
        self._cached_ident = None
        self._slab_base = 0
        self._status_mgr = 0
        self._profile = None

    def _resolve(self, session, game: dict[str, Any]) -> tuple[int, int, StatusManagerBuildProfile] | None:
        build_id = getattr(session, 'build_id', None) or game.get('build_id')
        pid = game.get('pid')
        creation = str(game.get('creation', ''))
        mb = getattr(session, 'module_base', None)
        if not isinstance(build_id, str) or type(pid) is not int or not creation or not isinstance(mb, int) or mb <= 0:
            return None
        profile = KNOWN_STATUS_PROFILES_BY_BUILD.get(build_id)
        if profile is None:
            return None

        ident = (build_id, pid, creation, mb)
        if self._cached_ident == ident and self._status_mgr and self._profile == profile:
            return self._slab_base, self._status_mgr, profile

        self.invalidate()
        slab_raw = session.module_batch([(profile.pool_slab_rva, 8)])[0]
        slab_base = struct.unpack('<Q', slab_raw)[0]
        if not _is_plausible_user_ptr(slab_base):
            return None
        expected_vt = mb + profile.vtable_rva
        status_mgr = slab_base + profile.slab_instance_offset
        try:
            vt_raw = session.read(status_mgr, 8, mb + profile.pool_slab_rva, slab_base, 0x200)
        except PacketAnchorChanged:
            if _packet_invalidated(session):
                raise
            return None
        except (NativeReadError, ValueError):
            return None
        if struct.unpack('<Q', vt_raw)[0] != expected_vt:
            # After star-system transitions or cockpit recreation, Cobra's slab allocator
            # can place the new StatusManager instance past slot 0 (e.g. +0x6a8).
            # Scan the slab (<= 64KB in one fast read) to re-lock automatically.
            slab_size = 0x8000
            try:
                hdr = session.read(slab_base, 0x50, mb + profile.pool_slab_rva, slab_base, 0x200)
                if len(hdr) >= 0x50:
                    raw_sz = struct.unpack_from('<Q', hdr, 0x48)[0]
                    if 0x1000 <= raw_sz <= 0x10000:
                        slab_size = int(raw_sz)
            except PacketAnchorChanged:
                if _packet_invalidated(session):
                    raise
            except (NativeReadError, ValueError):
                pass
            try:
                slab_buf = _read_chunked(session, slab_base, slab_size, mb + profile.pool_slab_rva, slab_base, slab_size + 0x200)
            except PacketAnchorChanged:
                if _packet_invalidated(session):
                    raise
                return None
            except (NativeReadError, ValueError):
                return None
            found_addr = 0
            limit = len(slab_buf) - 0x150
            for off in range(profile.slab_instance_offset, max(profile.slab_instance_offset, limit + 1), 8):
                if struct.unpack_from('<Q', slab_buf, off)[0] == expected_vt:
                    found_addr = slab_base + off
                    break
            if not found_addr:
                return None
            status_mgr = found_addr

        self._cached_ident = ident
        self._slab_base = slab_base
        self._status_mgr = status_mgr
        self._profile = profile
        return slab_base, status_mgr, profile

    def read_snapshot(self, session, game: dict[str, Any]) -> LiveStatusSnapshot | None:
        """Read live StatusManager fields in a single ~0.4ms owned read inside an active packet."""
        resolved = self._resolve(session, game)
        if resolved is None:
            return None
        slab_base, status_mgr, profile = resolved
        mb = session.module_base
        read_span = max(0x300, (status_mgr - slab_base) + 0x300)
        try:
            raw = session.read(status_mgr, 0x150, mb + profile.pool_slab_rva, slab_base, read_span)
        except PacketAnchorChanged:
            self.invalidate()
            if _packet_invalidated(session):
                raise
            return None
        except (NativeReadError, ValueError):
            self.invalidate()
            return None
        if len(raw) < 0x148 or struct.unpack_from('<Q', raw, 0)[0] != mb + profile.vtable_rva:
            self.invalidate()
            return None

        fb = raw[0x98:0x98 + 56]
        flags = 0
        for i in range(32):
            if fb[i]:
                flags |= (1 << i)
        flags2 = 0
        for i in range(24):
            if fb[32 + i]:
                flags2 |= (1 << i)

        elapsed = struct.unpack_from('<f', raw, 0x88)[0]
        dirty = bool(raw[0x8C])
        fire_group = struct.unpack_from('<i', raw, 0xD0)[0]
        pip_sys, pip_eng, pip_wep = struct.unpack_from('<3i', raw, 0xD4)
        gui_focus = struct.unpack_from('<i', raw, 0xE0)[0]
        balance = struct.unpack_from('<q', raw, 0x100)[0]
        lat = struct.unpack_from('<f', raw, 0x108)[0]
        lon = struct.unpack_from('<f', raw, 0x10C)[0]
        planet_rad = struct.unpack_from('<f', raw, 0x114)[0]
        fuel_main = struct.unpack_from('<f', raw, 0x118)[0]
        fuel_res = struct.unpack_from('<f', raw, 0x11C)[0]
        cargo = struct.unpack_from('<f', raw, 0x120)[0]
        oxygen_raw = struct.unpack_from('<f', raw, 0x128)[0]
        health_raw = struct.unpack_from('<f', raw, 0x12C)[0]
        altitude = struct.unpack_from('<i', raw, 0x134)[0]
        heading = struct.unpack_from('<i', raw, 0x138)[0]
        legal_idx = struct.unpack_from('<i', raw, 0x13C)[0]

        def _clean_float(val: float, default: float = 0.0) -> float:
            return float(val) if math.isfinite(val) else default

        def _clean_unit_float(val: float) -> float | None:
            return float(val) if math.isfinite(val) and 0.0 <= val <= 1.0 else None

        return LiveStatusSnapshot(
            flags=flags,
            flags2=flags2,
            fire_group=int(fire_group),
            pips=(int(pip_sys), int(pip_eng), int(pip_wep)),
            gui_focus=int(gui_focus),
            balance=int(balance),
            fuel_main=_clean_float(fuel_main),
            fuel_reservoir=_clean_float(fuel_res),
            cargo=_clean_float(cargo),
            latitude=float(lat) if math.isfinite(lat) else None,
            longitude=float(lon) if math.isfinite(lon) else None,
            heading=int(heading),
            altitude=int(altitude),
            planet_radius=_clean_float(planet_rad),
            legal_state=LEGAL_STATE_NAMES.get(int(legal_idx)),
            disk_throttle_elapsed_s=_clean_float(elapsed),
            dirty=dirty,
            status_mgr_addr=status_mgr,
            oxygen=_clean_unit_float(oxygen_raw),
            health=_clean_unit_float(health_raw),
        )

    def read_etds_subsystems(self, session, game: dict[str, Any]) -> dict[str, int] | None:
        """Read 1-hop live subsystem interface pointers from ExternalToolsDataStore (+0x208..+0x5F0)."""
        resolved = self._resolve(session, game)
        if resolved is None:
            return None
        slab_base, status_mgr, profile = resolved
        mb = session.module_base
        read_span = max(0x640, (status_mgr - slab_base) + 0x640)
        try:
            raw = _read_chunked(session, status_mgr + 0x208, 0x3E8, mb + profile.pool_slab_rva, slab_base, read_span)
        except PacketAnchorChanged:
            self.invalidate()
            if _packet_invalidated(session):
                raise
            return None
        except (NativeReadError, ValueError):
            self.invalidate()
            return None
        if len(raw) < 0x3E8:
            return None
        out: dict[str, int] = {}
        for name, off in self.ETDS_SUBSYSTEM_OFFSETS.items():
            rel = off - 0x208
            if 0 <= rel <= len(raw) - 8:
                ptr = struct.unpack_from('<Q', raw, rel)[0]
                if _is_plausible_user_ptr(ptr):
                    out[name] = ptr
        return out
