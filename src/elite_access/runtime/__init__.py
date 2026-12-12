"""Modular product runtime package decomposed from the legacy monolith."""
from .assists import AssistsMixin
from .constants import (
    PRODUCT_ACTIVE,
    PRODUCT_COMMANDS,
    PRODUCT_OWNER_EXIT_PENDING,
    PRODUCT_RECOVERY,
    PRODUCT_STOPPED,
)
from .dashboard_helpers import DashboardHelpersMixin
from .dashboard_sync import DashboardSyncMixin
from .dashboard_tactical_sync import DashboardTacticalSyncMixin
from .game_attach import GameAttachMixin
from .hotkeys import HotkeysMixin
from .lifecycle import LifecycleMixin, _prune_old_sessions, validate_product_command
from .monitors_flight import FlightMonitorsMixin
from .monitors_tactical import TacticalMonitorsMixin
from .poll_loop import PollLoopMixin
from .radar_compass import RadarCompassMixin
from .session_bootstrap import SessionBootstrapMixin
from .speech_delivery import SpeechDeliveryMixin
from .worker import ProductWorker, run_product_worker

__all__ = [
    'AssistsMixin',
    'DashboardHelpersMixin',
    'DashboardSyncMixin',
    'DashboardTacticalSyncMixin',
    'FlightMonitorsMixin',
    'GameAttachMixin',
    'HotkeysMixin',
    'LifecycleMixin',
    'PRODUCT_ACTIVE',
    'PRODUCT_COMMANDS',
    'PRODUCT_OWNER_EXIT_PENDING',
    'PRODUCT_RECOVERY',
    'PRODUCT_STOPPED',
    'PollLoopMixin',
    'ProductWorker',
    'RadarCompassMixin',
    'SessionBootstrapMixin',
    'SpeechDeliveryMixin',
    'TacticalMonitorsMixin',
    '_prune_old_sessions',
    'run_product_worker',
    'validate_product_command',
]
