"""Refresh one selected card in a retained, same-screen HMenuPanel."""
from copy import deepcopy
from dataclasses import dataclass, replace
from functools import partial
import struct
from time import monotonic
from types import SimpleNamespace

from elite_access.observation_context import FenceRejected
from native.current_home_read import _require_unique_home as _require_unique_main_menu, _verify_packet
from native.current_home_route import compile_home_route
from native.current_menu_content import PreparedCurrentMenu, _Project, _digest, _text
from native.current_menu_probe import BUILD_ID, Limits, number, u64
from native.current_registered_dispatch import same_dispatch_record
from native.current_text_fence import current_text_exact_ranges
from native.help_menu_probe import HelpPacket
from native.late_text_probe import read_late_text_batch
from native.menu_discovery import DiscoveryPacket
from native.menu_watch_probe import PacketAnchorChanged, WatchPlan
from native.module_watch import ModuleWatchReads
from native.ui_scheduler_registry import REGISTRY_LOCKS_REQUEST


SCOPE = 'supported_help'
PANEL_CLASS = 'components.panels::HMenuPanel'
OPTIONS_SCOPE = 'supported_options'
PANEL_CLASSES = {SCOPE: PANEL_CLASS, OPTIONS_SCOPE: 'components.panels::HMenuPanelThin'}
ROW_CLASS = 'components::HMenuGlowButton'
SKIN_CLASS = 'skins::HMenuGlowButtonSkin'
SCENE = ('root_app', 'content', 'view_container', 'inner')
MAX_REQUESTS = 1900
MAX_MILLISECONDS = 1150
EXTENDED_MAX_REQUESTS = 3400


def _require(condition, reason):
    if not condition:
        raise ValueError('current_hmenu_read_' + reason)


def _identity(item):
    return tuple(number(item[key]) for key in ('as3', 'traits', 'display', 'owner_slot'))


def _item(item, *, class_name=None):
    result = dict(zip(('as3', 'traits', 'display', 'owner_slot'), _identity(item)))
    if class_name is not None:
        result['class'] = class_name
    return result


def _field_key(field, size):
    return number(field['address']), size, number(field['owner_slot']), number(field['owner']), field['span']


@dataclass(frozen=True)
class _Catalogs:
    all_catalogs: tuple
    catalog = WatchPlan.catalog

    def row(self, owner, name):
        row, = (row for group in self.catalog(owner['traits']) for row in group['slots']
                if row.get('name') == name)
        return number(row['row_address'])


@dataclass(frozen=True)
class HMenuReadProgram:
    route: object
    baseline: PreparedCurrentMenu
    session: object
    fence: object
    chain: dict
    catalogs: _Catalogs
    scene: tuple
    rows: tuple
    vector: dict
    focus_key: tuple
    root: dict
    owner: dict
    shared_binding: dict
    dispatch_record: tuple | None = None


class _CardPacket(HelpPacket):
    def __init__(self, program, io):
        super().__init__(program.catalogs, io, io.session.module_base)
        self.instances = {}

    def instance(self, *args, **kwargs):
        result = super().instance(*args, **kwargs)
        self.instances[result['as3']] = result
        return result


def _compile(io, report, fence, baseline, context, *, project=None):
    scope = baseline.scope
    route = compile_home_route(io, report, fence, scope_name=scope)
    _require(route is not None and type(baseline) is PreparedCurrentMenu and scope in PANEL_CLASSES
             and (type(baseline.content.local_enabled) is bool if scope == OPTIONS_SCOPE
                  else baseline.content.local_enabled is None), 'cold_source_unverified')
    if project is None:
        project = _Project(report, context, io.session.module_base)
        _require(baseline == project.project(), 'cold_source_unverified')
    project.envelope()
    project.horizontal()
    candidate, = report['candidates']
    details, chain = candidate['details'], candidate['chain']
    artifacts = details['artifacts']
    panel = artifacts['panel-summary.json']
    renderer = artifacts['renderer-summary.json']
    cold = _ColdReads(io)
    _require_unique_main_menu(cold, chain)
    graph = DiscoveryPacket(cold, io.session.module_base)
    recollected = graph.collect_current_chain(chain, defer_text=True)
    cold_renderer = graph.artifacts['renderer-summary.json']
    _require(recollected == details['menu'] and graph.artifacts['panel-summary.json'] == panel
             and cold_renderer['nodes'] == renderer['nodes']
             and cold_renderer['logical_renderer_vector'] == renderer['logical_renderer_vector']
             and cold_renderer['discovered_nodes'] == renderer['discovered_nodes'],
             'cold_scene_replay_disagrees')
    catalogs = _Catalogs(deepcopy(tuple(graph.current_catalogs.values())))
    menu = renderer['nodes'][1]
    container, = (node for node in renderer['discovered_nodes'] if node['path'] == [])
    container_display = number(container['address'])
    container_as3 = number(container['owner_slot']) - 0x88
    scene = (*tuple(_identity(panel[name]) for name in SCENE), _identity(panel['panels'][0]),
             _identity(menu), (container_as3, container_display))
    rows = tuple(_Project.item(row, wanted=ROW_CLASS) for row in cold_renderer['controls'])
    selection = (details['menu']['focused_index_zero_based'], project.focus['as3'])
    _require(rows == tuple(_Project.item(row, wanted=ROW_CLASS) for row in renderer['controls'])
             and 1 <= len(rows) <= 32 and len({row['as3'] for row in rows}) == len(rows)
             and len({row['display'] for row in rows}) == len(rows)
             and selection == (baseline.content.position - 1, rows[baseline.content.position - 1]['as3']),
             'cold_roster_disagrees')
    focus = details['focus_input_scope']['current_fields']['_currentFocus']
    focus_key = _field_key(focus, 8)
    _require(io.saved.get(focus_key) == struct.pack('<Q', selection[1]), 'cold_named_focus_disagrees')
    shared_binding = {name: deepcopy(project.binding[name]) for name in
                      ('focus_manager', 'input_scope', 'conditional_route', 'visible_vector')}
    dispatch_record = None
    if scope == OPTIONS_SCOPE:
        from native.current_registered_dispatch import compile_dispatch_record
        dispatch_record = compile_dispatch_record(io, report, fence._requests, scope=scope)
    return HMenuReadProgram(route, baseline, io.session, fence, deepcopy(chain), catalogs, scene, rows,
                            shared_binding['visible_vector'], focus_key, project.root,
                            project.owner, shared_binding, dispatch_record)


class _ColdReads:
    def __init__(self, io):
        self.session, self.limits = io.session, io.limits
        # The dependencies are replayed synchronously from the completed packet.
        self.started = monotonic()
        self.saved, self.modules = io.saved, io.modules
        self.pending_late_texts, self.pending_text_validators = [], []

    def read(self, *key):
        return self.saved[key]

    def module_read(self, *key):
        return self.modules[key]


def compile_hmenu_read(io, report, fence, baseline, context):
    """Retain scene identities and binding declarations from the completed cold packet."""
    try:
        _require(baseline.scope == SCOPE, 'cold_scope_unsupported')
        return _compile(io, report, fence, baseline, context)
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError, struct.error):
        return None


def compile_hmenu_options(io, report, fence, context):
    """Bind the Options scene while leaving the cold local proof for its caller."""
    try:
        project = _Project(report, context, io.session.module_base)
        baseline = project.project()
        candidate, = report['candidates']
        source, bound_candidate, scope, focus, raw = fence._local_enabled
        identity = ('as3', 'owner_slot', 'traits', 'display', 'class')
        _require(scope == baseline.scope == OPTIONS_SCOPE and source is report and bound_candidate is candidate
                 and focus == tuple(project.focus[key] for key in identity)
                 and type(raw) is bytes and raw in (b'\0', b'\1'), 'cold_options_local_proof_missing')
        baseline = replace(baseline, content=replace(baseline.content, local_enabled=raw == b'\1'))
        return _compile(io, report, fence, baseline, context, project=project)
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError, struct.error):
        return None


def _dispatch_record(program):
    if program.baseline.scope == OPTIONS_SCOPE:
        return program.dispatch_record
    return program.fence._hmenu_dispatch_record


def _root_module_read(io, rva, size):
    if (rva, size) != REGISTRY_LOCKS_REQUEST:
        return io.module_read(rva, size)
    # The root resolver checks the fast lock's writer nibble and the entire
    # slow word. Its low 28 fast bits are readers, which may legally change.
    # Omit only the first three reader-only bytes from the actual native
    # command. The remaining five bytes stay in one module-owned double read
    # and in the normal same-packet ledger for the final comparison.
    control = io.module_read(rva + 3, size - 3)
    # Only the internal root resolver receives this projected value. Its
    # lock diagnostics are discarded, and the raw receipt retains the
    # actual RVA, size and bytes returned by the collector.
    return bytes(3) + control


def _dispatch_count_aliased(io, key):
    end = key[0] + key[1]
    start = end - 4
    for address, size, anchor, owner, span in io.saved:
        distinct_read = (address, size, anchor, owner, span) != key
        if ((distinct_read and address < end and start < address + size)
                or (anchor < end and start < anchor + 8)):
            return True
    return any(left < end and start < right for left, right in current_text_exact_ranges(io))


def _read_current_root(io, program):
    dispatch = _dispatch_record(program)
    dispatch_key = None if dispatch is None else dispatch[1]
    readers_changed = False

    def read(*key):
        nonlocal readers_changed
        if key != dispatch_key or key not in io.saved:
            return io.read(*key)
        first = io.saved[key]
        actual = io.call('read', list(key), lambda: io.session.read(*key))
        if actual != first:
            _require(not _dispatch_count_aliased(io, key) and same_dispatch_record(first, actual),
                     'registered_dispatch_changed')
            readers_changed = True
        # The resolver compares a private byte ledger. Keep its first real
        # observation of this record, and retain all actual native samples.
        return first

    root_reads = SimpleNamespace(session=io.session, limits=io.limits, started=io.started, read=read,
                                 module_read=partial(_root_module_read, io))
    _require_unique_main_menu(root_reads, program.chain)
    return readers_changed


def _selection(graph, program):
    root = graph.from_display(number(program.chain['root']), number(program.chain['root_owner_slot']),
                              wanted_class='MainMenuApp')
    _require(graph.value(root, 'isOpen', 'boolean') and not graph.value(root, 'isClosing', 'boolean'),
             'root_closed_or_closing')
    content = graph.reference(root, 'content', wanted_class='components::Content')
    view = graph.reference(content, 'viewContainer', wanted_class='core.components::VBox')
    inner = graph.reference(view, '_content')
    panel_slot, = graph.children(graph.nodes[inner['display']], maximum=32)
    panel = graph.from_display(*panel_slot, wanted_class=PANEL_CLASSES[program.baseline.scope])
    menu = graph.reference(panel, 'menu', wanted_class='core.components::HMenu')
    scene = (root, content, view, inner, panel, menu)
    _require(tuple(map(_identity, scene)) == program.scene[:6], 'current_panel_changed')
    _require(not graph.value(menu, '_isFocused', 'boolean'), 'card_branch_focus_changed')
    if not graph.value(menu, '_isChildFocused', 'boolean'):
        return None
    renderer = graph.reference(menu, '_itemRendererContainer')
    _require((renderer['as3'], renderer['display']) == program.scene[6], 'current_card_container_changed')
    for child, parent in zip((*scene[1:], renderer), scene):
        graph.ascend(child['display'], parent['display'])
    index = graph.value(menu, '_focusedIndex', 'int32')
    rows, vector = graph.logical_renderers(menu, renderer)
    row_identities = tuple({**_item(row, class_name=ROW_CLASS), 'display_owner_slot': slot} for row, slot, _ in rows)
    _require(row_identities == program.rows
             and {key: number(vector[key]) for key in program.vector} == program.vector,
             'current_vector_changed')
    flags = tuple(graph.value(row, '_isFocused', 'boolean') for row, _, _ in rows)
    named = u64(graph.io.read(*program.focus_key))
    _require(0 <= index < len(rows) and named == rows[index][0]['as3']
             and flags == tuple(position == index for position in range(len(rows))), 'named_index_onehot_disagrees')
    row, _, _ = rows[index]
    named_item = graph.instance(named, program.focus_key[0], expected=row, wanted_class=ROW_CLASS)
    path = graph.ascend(row['display'], root['display'])
    return index, row, named_item, tuple(node['address'] for node in path), menu, flags, rows


def _chosen_text(graph, row, root, row_path):
    skin = graph.reference(row, '_skin', wanted_class=SKIN_CLASS)
    fields, sources, declarations = [], [], []
    for name in ('labelField', 'descriptionField'):
        text = graph.reference(skin, name, text=True)
        path = tuple(node['address'] for node in graph.ascend(text['display'], root, required=skin['display']))
        _require(0 < path.index(skin['display']) < path.index(row['display'])
                 and path[path.index(row['display']):] == row_path, 'current_text_owner_path_disagrees')
        fields.append(text)
        sources.append({'text': _item(text), 'path': path,
                        'bindings': [('_skin', _item(skin, class_name=SKIN_CLASS)), (name, _item(text))]})
        declarations.append((graph.plan.row(row, '_skin'), graph.plan.row(skin, name)))
    _require(fields[0]['as3'] != fields[1]['as3'] and fields[0]['display'] != fields[1]['display'],
             'card_text_instances_alias')
    return tuple(fields), tuple(sources), tuple(declarations)


def _recheck_structure(io, program, structural_keys, *, root_readers_changed):
    io.phase = 'hmenu_late_structure'
    dispatch = _dispatch_record(program)
    dispatch_key = dispatch[1] if dispatch is not None and dispatch[1] in structural_keys else None
    if dispatch_key is not None and _dispatch_count_aliased(io, dispatch_key):
        _require(not root_readers_changed, 'registered_dispatch_count_aliased')
        dispatch_key = None
    io._recheck_group('read', tuple(key for key in reversed(structural_keys) if key != dispatch_key), io.read)
    io._recheck_group('object', tuple(io.objects), io.object_fields)
    io.phase = 'end_recheck'
    io._recheck_group('module', tuple(io.modules), partial(io.module_read, _registry_end_read=True))
    if dispatch_key is not None:
        actual = io.call('read', list(dispatch_key), lambda: io.session.read(*dispatch_key))
        _require(same_dispatch_record(io.saved[dispatch_key], actual), 'registered_dispatch_changed')


def _prepared(program, index, named, path, sources, declarations, label, description, *, local_enabled=None):
    row = program.rows[index]
    binding = {**program.shared_binding, 'named_focus_owner': _item(named, class_name=ROW_CLASS),
               'focus_display_path': path, 'control': row,
               'label_source': sources[0], 'description_source': sources[1],
               'label_binding_rows': declarations[0], 'description_binding_rows': declarations[1]}
    baseline = program.baseline
    context_texts = (('description', description),)
    envelope = {'scope': baseline.scope, 'current': binding, 'context_texts': context_texts,
                'displayed_value': None, 'expanded': None, 'numeric_range': (),
                'position_scope': baseline.content.position_scope}
    content = replace(baseline.content, label=label, position=index + 1, local_enabled=local_enabled,
                      control_id='control:' + _digest({'root': program.root, 'control': row, 'owner': program.owner}))
    return replace(baseline, content=content, context_texts=context_texts, binding_fingerprint=_digest(envelope))


def _read_card(program, io, graph, selection, *, guard, root_readers_changed):
    index, row, named, path, menu, flags, rows = selection
    local = None
    if program.baseline.scope == OPTIONS_SCOPE:
        from native.current_options_hmenu_enabled import read_selected_enabled
        guard()
        io.phase = 'hmenu_current_enabled'
        local = read_selected_enabled(io, row, named, guard=guard)
    text_start = len(io.saved)
    io.phase = 'discovery'
    fields, sources, declarations = _chosen_text(graph, row, program.root['display'], path)
    structural_keys = tuple(io.saved)
    io.phase = 'end_recheck'
    io._recheck_group('read', structural_keys[text_start:], io.read)
    guard()
    label, description = read_late_text_batch(tuple((graph, field) for field in fields), io=io)
    _require(all(item['dependency_rechecks_complete'] is True and item['native_packet_id'] == io.session.packet_id
                 for item in (label, description)), 'text_unverified')
    label = _text(label['text'], 'hmenu_label_unverified')
    description = _text(description['text'], 'hmenu_description_unverified', empty=True)
    text_keys = tuple(io.saved)[len(structural_keys):]
    _recheck_structure(io, program, structural_keys, root_readers_changed=root_readers_changed)
    io.phase = 'hmenu_late_text'
    io._recheck_group('read', text_keys[::-1], io.read)
    io.phase = 'hmenu_final_selection'
    _require(tuple(graph.value(row, '_isFocused', 'boolean') for row, _, _ in reversed(rows)) == flags[::-1]
             and graph.value(menu, '_focusedIndex', 'int32') == index
             and u64(io.read(*program.focus_key)) == row['as3'], 'focus_changed')
    if local is not None:
        local.recheck(io)
    guard()
    return _prepared(program, index, named, path, sources, declarations, label, description,
                     local_enabled=None if local is None else local.enabled)


def read_current_hmenu(program, session, *, guard, emit, context=None):
    """Return fresh selected content only after its original reader validates End."""
    _require(type(program) is HMenuReadProgram and session is program.session and not program.fence.retired
             and session.packet_id is None and not session.connection_failed and not session.closed
             and session.build_id == BUILD_ID, 'reader_changed')
    guard()
    scoped_options = program.baseline.scope == OPTIONS_SCOPE
    # Options validates the selected getter. The footer needs fresh ancestry
    # and TextField metadata that the initial card listing cannot supply.
    max_requests = EXTENDED_MAX_REQUESTS if scoped_options or context is not None else MAX_REQUESTS
    io = ModuleWatchReads(session, Limits(max_requests=max_requests, max_seconds=MAX_MILLISECONDS / 1000), emit)
    start = session.begin(max_requests, MAX_MILLISECONDS)
    prior = program.fence.baseline_packet_id
    try:
        io.phase = 'registry_collection'
        root_readers_changed = _read_current_root(io, program)
        guard()
        io.phase = 'hmenu_route'
        program.route.check(io)
        guard()
        io.phase = 'discovery'
        graph = _CardPacket(program, io)
        selection = _selection(graph, program)
        if selection is None:
            _require(not scoped_options and context is not None, 'card_branch_focus_changed')
            from native.current_hmenu_footer import refresh_hmenu_footer
            current = refresh_hmenu_footer(program, io, context, guard=guard,
                                           root_readers_changed=root_readers_changed)
            branch = 'footer'
        else:
            current = _read_card(program, io, graph, selection, guard=guard,
                                 root_readers_changed=root_readers_changed)
            branch = 'card'
    except BaseException as error:
        if session.packet_id == start['packet_id'] and not session.connection_failed and not session.closed:
            sent = session.command_id - start['packet_id']
            superseded = isinstance(error, FenceRejected) and error.code == 'input_changed_before_packet'
            try:
                end = session.end_retry() if superseded else session.end()
            except PacketAnchorChanged:
                if superseded:
                    raise FenceRejected('hmenu_input_superseded') from error
                raise
            _verify_packet(session, start, end, sent, prior, allow_empty=True)
            if superseded:
                raise FenceRejected('hmenu_input_superseded') from error
        raise
    end = session.end_retry()
    _verify_packet(session, start, end, io.count, prior)
    guard()
    return current, {
        'kind': 'verified_current_hmenu_roster', 'complete': True, 'baseline_packet_id': prior,
        'packet_start': start, 'packet_end': end, 'request_count': io.count, 'row_count': len(program.rows),
        'dispatch_readers_changed_at_root': root_readers_changed, 'scope': current.scope, 'focus_branch': branch,
    }
