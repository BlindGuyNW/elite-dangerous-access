"""Build-bound native singleton vtable RVAs for Elite Dangerous.

Every entry is strictly keyed by the verified ``EliteDangerous64.exe`` SHA-256 build ID.
Unknown builds fail closed (callers return ``None`` and never extrapolate offsets).
"""
from __future__ import annotations

KNOWN_SINGLETON_VTABLES_BY_BUILD: dict[str, dict[str, int]] = {
    'ed5a8f8cd10f9a80d3bda5badd7ba1d4fcfc15996c8c7e018852cb170e264b63': {
        'DockingHudCtrl': 0x5321198,
        'ShipDockingComponent': 0x5315d28,
        'RadarRenderSystem': 0x54f5c50,
        'FSSCtrl': 0x51b65f0,
        'ShipTargetHudCtrl': 0x531fe28,
        'CollisionWarning': 0x5337868,
        'DataStore': 0x55dc218,
        'StatusManager': 0x533aef0,
    },
    'acfbf3b2e497bb93390756dbb8c8e763982a22b14e790574a0f249bb1cbb18fd': {
        'DockingHudCtrl': 0x53d4238,
        'ShipDockingComponent': 0x53c8628,
        'RadarRenderSystem': 0x55ab908,
        'FSSCtrl': 0x5266c28,
        'ShipTargetHudCtrl': 0x53d2b08,
        'CollisionWarning': 0x53ea7d0,
        'DataStore': 0x56947c8,
        'StatusManager': 0x53ede80,
    },
    'ab682e9ac14c595729e260b7ee952b396672b0865a4a841f6782c51ed26d229e': {
        'DockingHudCtrl': 0x53d4468,
        'ShipDockingComponent': 0x53c8790,
        'RadarRenderSystem': 0x55abb88,
        'FSSCtrl': 0x5266cf8,
        'ShipTargetHudCtrl': 0x53d2c78,
        'CollisionWarning': 0x53eaa18,
        'DataStore': 0x5694a28,
        'StatusManager': 0x53ee0c0,
    },
    'b1e9c86ca6c3d7ea693cc86972562cedd6251702b19d1e1565b37108378ae8ae': {
        'DockingHudCtrl': 0x53d4518,
        'ShipDockingComponent': 0x53c8840,
        'RadarRenderSystem': 0x55abbf8,
        'FSSCtrl': 0x5266d80,
        'ShipTargetHudCtrl': 0x53d2d28,
        'CollisionWarning': 0x53eaac8,
        'DataStore': 0x5694b08,
        'StatusManager': 0x53ee170,
    },
}

REQUIRED_SINGLETON_VTABLES: tuple[str, ...] = (
    'DockingHudCtrl',
    'ShipDockingComponent',
    'RadarRenderSystem',
    'FSSCtrl',
    'ShipTargetHudCtrl',
)
