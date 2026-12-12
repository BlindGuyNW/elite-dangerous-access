"""Read the retained FocusManager slot as a provisional wake signal."""

from dataclasses import dataclass
from time import perf_counter_ns

from native.current_hmenu_read import HMenuReadProgram, PANEL_CLASSES
from native.current_home_read import HomeReadProgram, _verify_packet
from native.current_home_roster import HomeRoster
from native.current_home_route import HomeRoute
from native.current_menu_content import PreparedCurrentMenu
from native.current_menu_probe import BUILD_ID, identity_key
from native.current_read_fence import CurrentReadFence
from native.menu_watch_probe import PacketAnchorChanged


_READS = 2
_MAX_MILLISECONDS = 200


@dataclass(frozen=True, eq=False)
class FocusCue:
    program: HomeReadProgram | HMenuReadProgram
    previous_sample: bytes
    sample: bytes
    first_started_perf_counter_ns: int
    last_returned_perf_counter_ns: int
    packet_id: int
    native_end_command: int
    scope: str


def _require(condition, reason):
    if not condition:
        raise ValueError('current_focus_cue_' + reason)


def read_focus_cue(program, session):
    """Return two owned observations only after the original reader validates End."""
    _require(type(program) in (HomeReadProgram, HMenuReadProgram)
             and type(program.baseline) is PreparedCurrentMenu, 'program_unverified')
    scope = program.baseline.scope
    route = program.route
    fence = None
    if type(program) is HomeReadProgram:
        roster = program.roster
        _require(scope == 'supported_home' and type(roster) is HomeRoster and roster.session is session
                 and len(roster._selection) == 2,
                 'home_enrollment_changed')
        prior, key = roster.baseline_packet_id, roster._selection[0]
    else:
        fence = program.fence
        _require(scope in PANEL_CLASSES and program.session is session and type(fence) is CurrentReadFence
                 and fence.session is session and not fence.retired, 'hmenu_enrollment_changed')
        prior, key = fence.baseline_packet_id, program.focus_key

    _require(type(route) is HomeRoute and route.session is session and route.baseline_packet_id == prior
             and route.module_base == session.module_base and route.identity == identity_key(session.game)
             and session.build_id == BUILD_ID and session.packet_id is None
             and not session.connection_failed and not session.closed, 'reader_changed')
    _require(type(key) is tuple and len(key) == 5 and all(type(item) is int for item in key), 'field_key_invalid')
    address, width, slot, owner, span = key
    _require(width == 8 and 0 < min(address, slot, owner) and not (address | slot | owner) & 7
             and 8 <= span <= 1048576 and owner <= address and address + width <= owner + span < 1 << 47
             and slot + 8 < 1 << 47, 'field_key_invalid')

    before = session.command_id
    _require(type(prior) is int and type(before) is int and 0 < prior < before, 'baseline_unverified')
    start = session.begin(_READS, _MAX_MILLISECONDS)
    packet = start['packet_id']
    try:
        _require(type(packet) is int and packet == session.packet_id == session.command_id == before + 1
                 and type(start.get('max_commands')) is int and start['max_commands'] == _READS
                 and type(start.get('max_elapsed_ms')) is int and start['max_elapsed_ms'] == _MAX_MILLISECONDS,
                 'native_begin_unverified')
        first_started = perf_counter_ns()
        first = session.read(*key)
        last = session.read(*key)
        last_returned = perf_counter_ns()
    except Exception:
        if session.packet_id == packet == before + 1 and not session.connection_failed and not session.closed:
            sent = session.command_id - packet
            try:
                end = session.end_retry()
            except PacketAnchorChanged:
                pass  # The native reader confirmed it discarded the original packet.
            else:
                _verify_packet(session, start, end, sent, prior, allow_empty=True)
        raise
    end = session.end_retry()
    _verify_packet(session, start, end, _READS, prior)
    _require(all(type(sample) is bytes and len(sample) == width for sample in (first, last)), 'sample_invalid')
    _require(fence is None or not fence.retired, 'hmenu_enrollment_changed')
    return FocusCue(program, first, last, first_started, last_returned, packet, end['command_id'], scope)
