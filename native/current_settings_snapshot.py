"""Same-reader validation of the current Presets control or its open list.

The settings route identifies the local control and popup, without exposing a
General/Ship/SRV category identity. Retain the complete original route and
owner fence. Changes to the selected row or its value require rediscovery.
"""

from dataclasses import dataclass
import struct

from native.as3_catalog import BUILD_ID
from native.current_home_read import _verify_packet
from native.current_menu_content import PreparedCurrentMenu, _Project
from native.current_menu_probe import MenuPacket, number
from native.current_read_fence import CurrentReadFence
from native.current_root_name_counter_fence import _same_cold_candidate
from native.help_menu_probe import HelpPacket


FOCUS_SCOPE = 'local_settings_focus'
LIST_SCOPE = 'local_settings_choice_list'
RESULT_KIND = 'verified_current_settings_snapshot'
_COMBO = 'frontend.components::ComboBoxItemRenderer'


def _require(condition, reason):
    if not condition:
        raise ValueError('current_settings_snapshot_' + reason)


@dataclass(frozen=True)
class SettingsSnapshotProgram:
    baseline: PreparedCurrentMenu
    fence: CurrentReadFence


class _SelectedSource:
    """Read the completed packet's exact selected evidence without wire I/O."""

    def __init__(self, io, fence):
        self.limits, self.saved = io.limits, io.saved
        self.dynamic = fence.text_refresh.dynamic_keys if fence.text_refresh else frozenset()
        self.ranges = {}
        for kind, args, expected, _ in fence._requests:
            if kind == 'read':
                self.ranges.setdefault(args[2:], []).append((args[0], expected))

    def read(self, address, size, owner_slot, owner, span):
        key = (address, size, owner_slot, owner, span)
        raw = self.saved[key]
        covered = any(start <= address and address + size <= start + len(expected)
                      and expected[address - start:address - start + size] == raw
                      for start, expected in self.ranges.get(key[2:], ()))
        _require(covered or key in self.dynamic, 'selected_dependency_not_fenced')
        return raw


def _selected_row(source, project, row, vector, field, position):
    manager = project.input_scope['current_fields']['_currentFocus']
    address, slot, owner, span = (number(manager[name]) for name in ('address', 'owner_slot', 'owner', 'span'))
    _require(source.read(address, 8, slot, owner, span) == struct.pack('<Q', project.focus['as3']),
             'cold_named_focus_disagrees')

    focus, offset = project.focus, number(field['offset'])
    # The renderer field uses the control evidence's owner slot, which can
    # differ from the FocusManager's named reference slot for the same object.
    selected = project.binding['control']
    _require(field['value'] is True and field['type'] == 'boolean'
             and source.read(focus['as3'] + offset, 1, selected['owner_slot'], focus['as3'], offset + 1) == b'\1',
             'cold_local_focus_disagrees')

    pointer, vector_slot, data = (number(vector[name]) for name in ('address', 'owner_slot', 'data'))
    count = vector['count']
    _require(source.read(pointer + 0x58, 16, vector_slot, pointer, 0x78) == struct.pack('<2Q', data, count),
             'cold_vector_header_disagrees')
    body = source.read(data, count * 32, pointer + 0x58, data, count * 32)
    flags, instance = struct.unpack_from('<I12xQ', body, (position - 1) * 32)
    _require(flags & 0x1f == 0xc and not flags & 0x200 and instance == row['as3'], 'cold_vector_row_disagrees')


def _selected_text(source, base, binding, expected):
    text = binding['text']
    graph = HelpPacket(None, source, base)
    graph.instance(text['as3'], text['owner_slot'], expected=text, text=True)
    node = graph.nodes[text['display']]
    _require(MenuPacket.text(graph.menu, node) == expected, 'cold_selected_text_disagrees')


def compile_settings_snapshot(io, report, fence, prepared, context):
    """Enroll only an original completed Presets visit and its whole fence."""
    try:
        if type(prepared) is not PreparedCurrentMenu or prepared.scope not in (FOCUS_SCOPE, LIST_SCOPE):
            return None
        candidate = _same_cold_candidate(io, report)
        session = io.session
        _require(candidate is not None and type(fence) is CurrentReadFence and fence.session is session
                 and not fence.retired and fence.baseline_packet_id == io.module_packet_id
                 and report['complete'] is True and candidate['root_class'] == 'OptionScreen2App'
                 and session.build_id == BUILD_ID and fence.base == session.module_base,
                 'cold_source_unverified')
        _verify_packet(session, report['packet_start'], report['packet_end'], io.count, 0)
        project = _Project(report, context, session.module_base)
        _require(project.project() == prepared, 'cold_projection_disagrees')
        source = _SelectedSource(io, fence)
        binding, menu, content = project.binding, project.menu, prepared.content
        if prepared.scope == FOCUS_SCOPE:
            summary = menu['focused_summary']
            _require(binding['control']['class'] == _COMBO and content.label.removesuffix('\r') == 'Presets'
                     and prepared.expanded is False, 'closed_presets_unverified')
            _selected_row(source, project, binding['row'], summary['logical_renderer_vector'],
                          summary['fields']['_isFocused'], content.position)
            _selected_text(source, project.base, binding['value_source'], content.value)
        else:
            _require(dict(prepared.context_texts)['caption'].removesuffix('\r') == 'Presets'
                     and prepared.expanded is True, 'open_presets_unverified')
            _selected_row(source, project, binding['control'], menu['logical_renderer_vector'],
                          menu['focused_option']['fields']['_isFocused'], content.position)
            _selected_text(source, project.base, binding['caption_source'], menu['label'])
            _selected_text(source, project.base, binding['displayed_value_source'], prepared.displayed_value)
        _selected_text(source, project.base, binding['label_source'], content.label)
        return SettingsSnapshotProgram(prepared, fence)
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError, struct.error):
        return None


def read_current_settings_snapshot(program, session, *, guard, emit):
    """Return the current selection when its complete original proof survives."""
    _require(type(program) is SettingsSnapshotProgram and session is program.fence.session
             and not program.fence.retired and session.packet_id is None
             and not session.closed and not session.connection_failed, 'reader_changed')
    guard()
    try:
        result = program.fence.check(session, emit=emit)
        _require(result.get('complete') is True and result.get('all_current_text_values_equal') is True,
                 result.get('error', {}).get('message', 'fresh_proof_unverified'))
        _verify_packet(session, result['packet_start'], result['packet_end'], result['request_count'],
                       program.fence.baseline_packet_id)
    except BaseException:
        program.fence.retire()
        raise
    # If an input supersedes a clean packet, discard this readback. The next
    # request must reread the whole fence and may rediscover a different row.
    guard()
    return program.baseline, {**result, 'kind': RESULT_KIND, 'scope': program.baseline.scope}
