"""In-memory UI samples whose owned ranges can be checked in a fresh read."""
from dataclasses import dataclass


_MAX_READ = 4096


@dataclass(frozen=True)
class OwnedReadSnapshot:
    blocks: tuple

    @classmethod
    def from_reads(cls, reads):
        """Join contiguous observed bytes only within the same owner and span."""
        by_owner = {}
        for key, raw in reads.items():
            if type(key) is not tuple or len(key) != 5 or any(type(item) is not int for item in key):
                raise ValueError('ui_snapshot_read_shape_invalid')
            address, size, slot, owner, span = key
            if (min(slot, owner) <= 0 or slot % 8 or not 1 <= size <= _MAX_READ
                    or not 1 <= span <= 1048576 or not owner <= address < address + size <= owner + span < 1 << 47
                    or type(raw) is not bytes or len(raw) != size):
                raise ValueError('ui_snapshot_read_bounds_invalid')
            by_owner.setdefault((slot, owner, span), []).append((address, raw))
        blocks = []
        for owner, ranges in by_owner.items():
            spans = []
            for address, raw in sorted(ranges):
                if spans and address <= spans[-1][0] + len(spans[-1][1]):
                    start, prior = spans[-1]
                    offset = address - start
                    overlap = min(len(prior) - offset, len(raw))
                    if prior[offset:offset + overlap] != raw[:overlap]:
                        raise ValueError('ui_snapshot_overlapping_reads_disagree')
                    spans[-1] = (start, prior + raw[overlap:])
                else:
                    spans.append((address, raw))
            for start, raw in spans:
                for offset in range(0, len(raw), _MAX_READ):
                    chunk = raw[offset:offset + _MAX_READ]
                    blocks.append(((start + offset, len(chunk), *owner), chunk))
        return cls(tuple(blocks))

    def recheck(self, read, dispatch):
        """Compare all bytes against uncached reads without changing the original ledger."""
        expected = dict(self.blocks)

        def compare(*key):
            read(key, expected[key])

        dispatch(tuple(expected), compare)


@dataclass(frozen=True)
class CurrentUiSnapshot:
    """An enrolled screen and its refresh adapter for one collector lifetime."""
    session: object
    scope: str
    program: object
    read_current: object

    @property
    def baseline(self):
        return self.program.baseline

    def read(self, session, *, guard, emit):
        if (session is not self.session or session.packet_id is not None
                or session.closed or session.connection_failed):
            raise ValueError('ui_snapshot_session_changed')
        guard()
        before = session.command_id
        current, result = self.read_current(self.program, session, guard=guard, emit=emit)
        end = result.get('packet_end', {})
        if type(end) is not dict:
            raise ValueError('ui_snapshot_refresh_unverified')
        packet, count = end.get('packet_id'), result.get('request_count')
        if (current.scope != self.scope or result.get('complete') is not True
                or type(packet) is not int or packet != before + 1
                or type(count) is not int or count <= 0
                or end.get('validated') is not True or end.get('pending') is not False
                or end.get('identity_and_file_verified_at_end') is not True
                or end.get('mapping_validation') != 'packet_observed_pages_initial_ranges_and_end_v3'
                or end.get('commands') != count or end.get('command_id') != packet + count + 1
                or session.command_id != end['command_id'] or session.packet_id is not None
                or session.closed or session.connection_failed):
            raise ValueError('ui_snapshot_refresh_unverified')
        guard()
        return current, result
