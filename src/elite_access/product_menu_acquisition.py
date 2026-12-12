"""Host wiring for fixed read-only diagnostics, separate from menu speech.

The checked-in manifest is reviewed configuration owned by this host. Captures,
research commands and CLI arguments cannot enroll a collector or change it.
No manifest is generated from observed files at product startup.
"""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from .menu_acquisition import AcquisitionNotReady, BackendCapture, MenuAcquisition


_INVALIDATION_CODES = {
    ('UISchedulerDiscoveryError', 'ui_scheduler_discovery_group_count_outside_supported_bounds'):
        'registry_group_count_unverified',
    ('NativeReadError', 'memory_mapping_changed'): 'native_mapping_changed',
    **{('ValueError', 'focus_current_binding_missing_or_ambiguous:' + name): 'focus_binding_unverified'
       for name in ('getFocus', 'setFocus', 'bubbleInputThroughFocusChain', 'currentFocus', '_currentFocus')},
}


def _reason_code(result):
    """Translate only this fixed backend's known diagnostic schema.

    The raw artifact still preserves the original cause. Unknown/malformed
    diagnostic values receive a generic code, never arbitrary nested text.
    This translation cannot change outcome, completeness, fields or eligibility.
    """
    fallback = {'unsupported': 'capture_unsupported', 'invalidated': 'capture_invalidated'}
    default = fallback.get(result.outcome)
    if result.source != 'native_research' or not isinstance(result.diagnostics, dict):
        return default
    raw = result.diagnostics.get('raw_result')
    if (not isinstance(raw, dict) or raw.get('kind') != 'addressless_registered_ui_research'
            or raw.get('product_eligible') is not False):
        return default
    if result.outcome == 'invalidated' and raw.get('complete') is False and raw.get('state') == 'invalidated':
        error = raw.get('error')
        if isinstance(error, dict) and isinstance(error.get('type'), str) and isinstance(error.get('message'), str):
            return _INVALIDATION_CODES.get((error['type'], error['message']), default)
    elif result.outcome == 'unsupported' and raw.get('complete') is True:
        if raw.get('state') == 'no_registered_target_root' and raw.get('candidates') == []:
            return 'registered_target_root_absent'
        candidates = raw.get('candidates')
        if isinstance(candidates, list) and candidates and all(
                isinstance(c, dict) and c.get('state') == 'unsupported_root_class' for c in candidates):
            return 'registered_root_class_unsupported'
    return default


class _DiagnosticReasonBackend:
    """The same single-worker owner, with a bounded status-code translation."""
    def __init__(self, backend):
        self.backend = backend

    def capture(self, context, control):
        result = self.backend.capture(context, control)
        if not isinstance(result, BackendCapture):
            return result  # The worker's existing contract rejects it.
        return replace(result, reason_code=_reason_code(result))

    def close(self):
        return self.backend.close()


def create_menu_acquisition(project: Path) -> MenuAcquisition:
    project = Path(project).resolve(strict=True)

    def backend():
        # This factory performs no process access before returning its owner.
        from native.registered_ui_acquisition import ReadOnlyPins, RegisteredUiAcquisitionBackend
        try:
            path = (project / 'config/menu-acquisition-pins.json').resolve(strict=True)
            if not path.is_relative_to(project) or path.stat().st_size > 131072:
                raise ValueError('manifest_path_or_size_invalid')
            document = json.loads(path.read_text(encoding='utf-8'))
            if (not isinstance(document, dict) or set(document) != {
                    'schema', 'scope', 'build_id', 'collector_sha256', 'sources'}
                    or type(document['schema']) is not int or document['schema'] != 1
                    or document['scope'] != 'read_only_menu_diagnostics'):
                raise ValueError('manifest_contract_invalid')
            pins = ReadOnlyPins(document['build_id'], document['collector_sha256'], document['sources'])
            return _DiagnosticReasonBackend(RegisteredUiAcquisitionBackend(project, pins))
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise AcquisitionNotReady('host_read_only_manifest_unavailable:' + type(error).__name__) from error

    return MenuAcquisition(backend)
