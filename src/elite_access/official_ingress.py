"""Host-only typed file receipts, separate from the unchanged official payload.

A receipt identifies bytes read by this reader. It does not identify the game
process that wrote them or establish that the current game world is active.
Saved JSON is never converted into a live reader capability here.
"""
from __future__ import annotations

from .official_data import OfficialOrigin, OfficialSample
from .protocol import Observation


OFFICIAL_RECEIPT_CONTRACT = 'adjacent_file_receipt_v1'


_CONTINUITY_BREAKS = {
    'journal': frozenset({
        'invalid_journal_record', 'journal_line_too_large', 'journal_rewritten',
        'journal_rotated', 'stale_journal_record', 'future_journal_record',
        'journal_missing', 'journal_read_failed', 'journal_changed_during_read',
        'directory_read_failed',
    }),
    'status': frozenset({
        'invalid_status_snapshot', 'status_changed_during_read', 'status_replaced_during_read',
        'status_missing', 'status_replaced_without_new_snapshot', 'stale_status', 'future_status',
        'status_timestamp_regressed',
    }),
}


def official_diagnostic_breaks_continuity(source: str, code: str | None) -> bool:
    return type(code) is str and code in _CONTINUITY_BREAKS[source]


def ordered_official_batch(samples, diagnostics, *, source: str, reader_run_id: str):
    """Merge reader gaps at their issuance position, before downstream use.

    A replacement diagnostic before a new sample must not invalidate that new
    sample afterward. Conversely, corruption after a valid row invalidates it.
    Unpositioned diagnostics cannot establish either ordering.
    """
    rows, previous = [], 0
    for index, sample in enumerate(samples):
        validate_official_sample(sample, source=source, reader_run_id=reader_run_id)
        revision = sample.origin.revision
        if revision <= previous:
            raise ValueError('official_batch_revision_not_increasing')
        previous = revision
        rows.append((revision, 0, index, 'sample', sample))
    for index, diagnostic in enumerate(diagnostics):
        if (type(diagnostic) is not dict or type(diagnostic.get('after_revision')) is not int
                or diagnostic['after_revision'] < 0):
            raise ValueError('official_diagnostic_position_unknown')
        rows.append((diagnostic['after_revision'], 1, index, 'diagnostic', diagnostic))
    return [(kind, item) for _, _, _, kind, item in sorted(rows, key=lambda row: row[:3])]


def validate_official_sample(sample, *, source: str, reader_run_id: str) -> OfficialSample:
    if type(sample) is not OfficialSample or type(sample.origin) is not OfficialOrigin:
        raise ValueError('official_sample_not_typed')
    if source not in {'journal', 'status'} or sample.origin.source != source:
        raise ValueError('official_sample_source_mismatch')
    if sample.origin.reader_run_id != reader_run_id:
        raise ValueError('official_sample_reader_mismatch')
    # OfficialOrigin and OfficialSample validate all invariants and canonical
    # SHA-256 on frozen construction; verify frozen shape without re-parsing JSON.
    if (type(getattr(sample, '_payload_json', None)) is not str
            or sample.origin.writer_process_verified is not False):
        raise ValueError('official_sample_shape_invalid')
    return sample


def append_official_sample(record, sample, *, source: str, reader_run_id: str) -> dict:
    sample = validate_official_sample(sample, source=source, reader_run_id=reader_run_id)
    payload = sample.payload
    event = record(source, payload['event'], payload)
    obs = Observation.from_dict(event)
    if obs.source != source or obs.kind != payload['event'] or obs.payload != payload:
        raise ValueError('official_record_payload_mismatch')
    # Preserve trace ingress time. Backdating it to the reader receipt would
    # reverse the global trace order when several samples are drained at once.
    record('system', 'official_source_receipt', {
        'source': source, 'observation_seq': obs.seq,
        'canonical_payload_sha256': sample.origin.canonical_payload_sha256,
        'origin': sample.origin.to_dict(),
        'writer_process_verified': False,
    })
    return event
