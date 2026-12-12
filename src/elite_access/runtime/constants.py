"""Shared product runtime phase and command constants."""
from __future__ import annotations

PRODUCT_COMMANDS = frozenset({'stop', 'resume', 'announce'})
PRODUCT_ACTIVE = 'product_observing'
PRODUCT_STOPPED = 'product_stopped'
PRODUCT_RECOVERY = 'product_recovery_required'
PRODUCT_OWNER_EXIT_PENDING = 'product_owner_exit_pending'
