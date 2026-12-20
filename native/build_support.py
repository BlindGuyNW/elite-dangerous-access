"""Which memory-reading features have verified offsets for a game build.

Each feature is answered only from the per-build tables its own reader already
uses, so this registry can never turn on a feature its reader would refuse.
It reports build-level support only: a reader may still return nothing at run
time (for example, when the collector lacks vtable scan support).

Cockpit monitors also need a way to tell that no menu is open: radar and
collision run only when menus or the live status reader work on the build
(see src/elite_access/ui/monitor_polling.py). The live status reader runs
inside the ship state hub, so it needs both the status profile and the ship
component pools (native/ship_state/hub.py).
"""
from __future__ import annotations

from native.as3_catalog import BUILD_ID as MENU_BUILD_ID
from native.radar_models import radar_visible_offset
from native.data_flow import is_native_data_flow_build_supported
from native.sensor_recipes import KNOWN_SENSOR_RECIPES_BY_BUILD
from native.status_bridge import KNOWN_STATUS_PROFILES_BY_BUILD
from native.ship_state.constants import KNOWN_SHIP_COMPONENT_POOLS_BY_BUILD
from native.singleton_recipes import KNOWN_SINGLETON_VTABLES_BY_BUILD

# Spoken order. 'live_data' is last because the Journal and Status files cover it.
FEATURES: tuple[str, ...] = (
    'menus', 'radar', 'contacts', 'docking', 'collision', 'ship_readouts', 'live_data',
)


def _has_vtables(build_id: str, *names: str) -> bool:
    vtables = KNOWN_SINGLETON_VTABLES_BY_BUILD.get(build_id) or {}
    # Same check as the readers (native/docking_bridge.py): bool is not a vtable.
    return all(type(vtables.get(name)) is int and vtables[name] > 0 for name in names)


def supported_features(build_id: str | None) -> frozenset[str]:
    """Return the features whose own per-build tables contain ``build_id``."""
    if not isinstance(build_id, str) or not build_id:
        return frozenset()
    menus = build_id == MENU_BUILD_ID
    live_status = (
        KNOWN_STATUS_PROFILES_BY_BUILD.get(build_id) is not None
        and bool(KNOWN_SHIP_COMPONENT_POOLS_BY_BUILD.get(build_id))
    )
    cockpit_known = menus or live_status
    # Same checks as read_radar_snapshot (native/radar_bridge.py): the vtable and
    # the verified visibility offset.
    radar = (
        cockpit_known
        and _has_vtables(build_id, 'RadarRenderSystem')
        and radar_visible_offset(build_id) is not None
    )
    checks = {
        'menus': menus,
        'radar': radar,
        'contacts': radar and bool(KNOWN_SENSOR_RECIPES_BY_BUILD.get(build_id)),
        'docking': _has_vtables(build_id, 'DockingHudCtrl', 'ShipDockingComponent'),
        'collision': cockpit_known and _has_vtables(build_id, 'CollisionWarning'),
        'ship_readouts': live_status,
        'live_data': is_native_data_flow_build_supported(build_id),
    }
    return frozenset(name for name in FEATURES if checks[name])


__all__ = ['FEATURES', 'supported_features']
