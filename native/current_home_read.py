"""Read the live selected row from one verified Home screen enrollment."""

from dataclasses import dataclass, replace
from itertools import groupby
from types import SimpleNamespace

from elite_access.observation_context import FenceRejected
from native.current_enabled_contract import _EnabledReads, _collect
from native.current_home_fast_enabled import compile_home_enabled
from native.current_home_fast_label import compile_home_labels, read_home_label
from native.current_home_roster import compile_home_roster
from native.current_home_route import compile_home_route
from native.current_menu_content import _Project, _digest
from native.current_menu_probe import BUILD_ID, Limits, identity_key, number
from native.current_registered_dispatch import same_dispatch_record
from native.home_discovery import HOME_LABEL_SKIN, HomeDiscoveryPacket
from native.late_text_probe import read_late_text_batch
from native.menu_watch_probe import PacketAnchorChanged
from native.module_watch import ModuleWatchReads
from native.registered_ui import RegisteredResourceChain, read_registered_buttons
from native.ui_scheduler_discovery import read_ui_scheduler_components
from native.ui_scheduler_registry import REGISTRY_LOCKS_REQUEST, _same_unlocked_registry_locks


@dataclass(frozen=True)
class HomeReadProgram:
    roster: object
    route: object
    baseline: object
    root: dict
    owner: dict
    root_checks: tuple
    label_name_nodes: frozenset
    labels: tuple
    enabled: object

    def prepare(self, row, skin, label_item, text, local_enabled):
        return replace(self.baseline, content=replace(self.baseline.content,
            control_id='control:' + _digest({'root': self.root, 'control': row, 'owner': self.owner}),
            label=text, local_enabled=local_enabled),
            binding_fingerprint=_digest({'row': row, 'skin': skin, 'label': label_item}))


def compile_home_read(io, report, fence, baseline, context):
    """Enroll only from the completed cold source accepted by the reader."""
    if type(baseline.content.local_enabled) is not bool:
        return None
    roster = compile_home_roster(io, report, fence)
    route = compile_home_route(io, report, fence) if roster is not None else None
    if route is None:
        return None
    try:
        root_checks = _compile_root_checks(io, roster.chain, fence)
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    projection = _Project(report, context, io.session.module_base)
    projection.envelope()
    projection.home()
    label = projection.binding['label_source']
    root_methods = projection.details['input_route']['root_methods']['catalog']['containers']
    label_name_nodes = frozenset(number(row['name_node']) for group in root_methods for row in group['slots']
                                 if row['storage_kind'] == 11) - {0}
    labels = compile_home_labels(io, report, fence) or (None,) * len(roster.rows)
    program = HomeReadProgram(roster, route, baseline, projection.root, projection.owner, root_checks,
                              label_name_nodes, labels, compile_home_enabled(io, report, fence))
    prepared = program.prepare(projection.binding['control'], label['bindings'][0][1],
        label['text'], baseline.content.label, baseline.content.local_enabled)
    return replace(program, baseline=prepared)


def _require(condition, reason):
    if not condition:
        raise ValueError('current_home_read_' + reason)


def _require_unique_home(io, chain):
    base = io.session.module_base
    registry = read_ui_scheduler_components(io.read, io.module_read, build_id=BUILD_ID, module_base=base)
    active = []
    seen = set()
    for component in registry['components']:
        group = read_registered_buttons(io, base, component)
        _require(group['settled'], 'unsettled_resource_group')
        for row in group['resources']:
            resource = number(row['resource'])
            _require(resource not in seen, 'duplicate_resource')
            seen.add(resource)
            if row['target_mask_set'] and row['passes_resource_dispatch_gate']:
                active.append(RegisteredResourceChain(io, base, []).chain(
                    resource, number(row['node']) + 16, number(group['manager'])))
    _require(active == [chain], 'current_resource_changed')


def _compile_root_checks(cold, chain, fence):
    checks = {}
    dispatch = fence._home_dispatch_record

    def retain(kind, key):
        raw = (cold.modules if kind == 'module' else cold.saved)[key]
        _require(type(raw) is bytes and len(raw) == key[1], 'cold_resource_read_missing')
        comparison = 'exact'
        if kind == 'module' and key == REGISTRY_LOCKS_REQUEST and fence._home_registry_fast_lock is not None:
            comparison = 'registry_lock'
        elif kind == 'read' and dispatch is not None and dispatch[:3] == (kind, key, raw):
            comparison = 'dispatch_lock'
        checks[kind, key] = (kind, key, raw, comparison)
        return raw

    # Resolve the unique registered root using only the cold packet's actual
    # owned reads. Retain the dependencies we used, without retaining its UI
    # semantics or address-discovery machinery on the input path.
    _require_unique_home(SimpleNamespace(session=cold.session,
        started=cold.started, limits=cold.limits,
        read=lambda *key: retain('read', key),
        module_read=lambda *key: retain('module', key)), chain)
    return tuple(checks.values())


def _check_root(io, checks, guard):
    io.phase = 'home_root'
    module_exact = tuple(sorted(
        ((key, expected) for kind, key, expected, comparison in checks
         if kind == 'module' and comparison == 'exact'),
        key=lambda item: item[0][0],
    ))
    heap_checks = sorted(
        ((kind, key, expected, comparison) for kind, key, expected, comparison in checks
         if kind != 'module'),
        key=lambda row: (min(row[1][0], row[1][2]), row[1][0]),
    )
    module_locks = tuple(
        (key, expected, comparison) for kind, key, expected, comparison in checks
        if kind == 'module' and comparison != 'exact'
    )
    if module_exact:
        samples = dict(module_exact)
        mismatch = None

        def compare_module(key):
            nonlocal mismatch
            try:
                if io.module_read(*key) != samples[key] and mismatch is None:
                    mismatch = ValueError('current_home_read_current_resource_changed')
            except ValueError as error:
                if str(error) != 'module_packet_value_changed':
                    raise
                if mismatch is None:
                    mismatch = error

        def before_module_window():
            if mismatch is not None:
                raise mismatch
            guard()

        batch_module = getattr(io, 'batch_module_recheck', None)
        if callable(batch_module):
            batch_module(tuple(samples), compare_module, lambda: len(samples), before_module_window)
        else:
            for key in samples:
                before_module_window()
                compare_module(key)
        before_module_window()

    for heap_run, group in groupby(heap_checks, lambda row: row[0] == 'read' and row[3] == 'exact'):
        if heap_run:
            samples = {key: raw for _kind, key, raw, _comparison in group}
            mismatch = None

            def compare(key):
                nonlocal mismatch
                try:
                    if io.read(*key) != samples[key] and mismatch is None:
                        mismatch = ValueError('current_home_read_current_resource_changed')
                except ValueError as error:
                    # PacketReads raises this only after consuming a complete response.
                    if str(error) != f'packet_value_changed:{hex(key[0])}:{key[1]}':
                        raise
                    if mismatch is None:
                        mismatch = error

            def before_window():
                if mismatch is not None:
                    raise mismatch
                guard()

            # Drain a dispatched window before rejecting a semantic mismatch.
            # Native read or owner failures still use the transport's cleanup.
            io.batch_heap_recheck(tuple(samples), compare, lambda: len(samples), before_window)
            before_window()
            continue
        for _kind, key, expected, comparison in group:
            if comparison == 'dispatch_lock':
                current = io.call('read', list(key), lambda: io.session.read(*key))
                same = same_dispatch_record(expected, current)
            else:
                current = io.read(*key)
                same = current == expected
            _require(same, 'current_resource_changed')

    for key, expected, comparison in module_locks:
        if comparison == 'registry_lock':
            current = io.call('module', list(key), lambda: io.session.module_read(*key))
            same = _same_unlocked_registry_locks(expected, current)
        else:
            current = io.module_read(*key)
            same = current == expected
        _require(same, 'current_resource_changed')


def _sample(roster, io, guard, *, reverse=False, short=False):
    io.phase = 'home_roster'
    return roster.sample(lambda keys: io.read_heap_values(keys, guard=guard), reverse=reverse, short=short)


def _current_label(io, program, row):
    io.phase = 'discovery'
    graph = HomeDiscoveryPacket(io, io.session.module_base)
    graph._slot_name_full_header_nodes = program.label_name_nodes
    selected = graph.from_display(number(row['display']), number(row['display_owner_slot']),
        expected=row, wanted_class=row['class']['qualified_name'])
    _require(selected['own_visible'], 'selected_row_hidden')
    skin = graph.reference(selected, '_skin', wanted_class=HOME_LABEL_SKIN)
    text = graph.reference(skin, 'labelField', text=True)
    graph.ascend(skin['display'], selected['display'])
    graph.ascend(text['display'], selected['display'], required=skin['display'])
    graph.ascend(selected['display'], program.root['display'])
    for owner in program.roster.focus_owner_slots:
        graph.instance(selected['as3'], owner, expected=row)
    return graph, selected, skin, text


def _current_local_enabled(io, selected):
    io.phase = 'home_local_enabled'
    packet = io.session.packet_id

    def current():
        _require(io.session.packet_id == packet and io.phase == 'home_local_enabled', 'local_packet_changed')

    view = _EnabledReads(io.read, io.module_read, io.session.module_base, current=current,
        batch_recheck=io.batch_heap_recheck)
    evidence = _collect(view, selected, local_value=True)['local_enabled_evidence']
    view.finish()
    value = evidence['local_enabled']
    field = evidence['current_field']
    key = tuple(number(field[name]) for name in ('address', 'size', 'owner_slot', 'expected_owner', 'span'))
    _require(type(value) is bool and view.dependencies.get(key) == bytes([value]), 'local_enabled_missing')
    return value, key


def _verify_packet(session, start, end, count, prior, *, allow_empty=False):
    pid, creation, _ = identity_key(session.game)
    packet = start['packet_id']
    _require(type(packet) is int and packet > prior and type(count) is int and count >= (0 if allow_empty else 1)
        and start['command_id'] == packet == end['packet_id']
        and all(row['pid'] == pid and row['creation_filetime'] == str(creation)
                and row['build_id'] == BUILD_ID and row['product_eligible'] is False
                and row['atomic_snapshot'] is False for row in (start, end))
        and start['pending'] is True and start['validated'] is False
        and start['mapping_validation'] == 'packet_observed_pages_ranges_end_pending_v3'
        and end['pending'] is False and end['validated'] is True and end['commands'] == count
        and end['first_command_id'] == (packet + 1 if count else 0)
        and end['last_command_id'] == (packet + count if count else 0)
        and end['command_id'] == session.command_id == packet + count + 1
        and end['identity_and_file_verified_at_end'] is True
        and end['mapping_validation'] == 'packet_observed_pages_initial_ranges_and_end_v3'
        and end['anchor_validation'] == 'per_request_and_end'
        and session.packet_id is None and not session.connection_failed and not session.closed,
        'native_packet_unverified')


def read_short_home_candidate(program, session, *, guard, emit):
    """Compare fresh focus and text in research, without issuing a readback."""
    roster = program.roster
    _require(session is roster.session and session.packet_id is None
             and not session.connection_failed and not session.closed, 'reader_changed')
    guard()
    limits = Limits(max_requests=2500, max_seconds=1.1)
    io = ModuleWatchReads(session, limits, emit)
    start = session.begin(limits.max_requests, 1100)
    try:
        _check_root(io, program.root_checks, guard)
        first = _sample(roster, io, guard, short=True)
        label_plan = program.labels[first.index]
        _require(label_plan is not None, 'short_label_not_enrolled')
        label = read_home_label(io, label_plan, focus_owner_slots=roster.focus_owner_slots, guard=guard)
        _check_root(io, program.root_checks, guard)
        _require(_sample(roster, io, guard, reverse=True, short=True) == first, 'focus_changed')
        guard()
    except BaseException:
        if session.packet_id == start['packet_id'] and not session.connection_failed and not session.closed:
            sent = session.command_id - start['packet_id']
            end = session.end_retry()
            _verify_packet(session, start, end, sent, roster.baseline_packet_id, allow_empty=True)
        raise
    end = session.end_retry()
    _verify_packet(session, start, end, io.count, roster.baseline_packet_id)
    guard()
    row = program.prepare(label.row, label.skin, label.text_item, label.text, None)
    return {'label': label.text, 'binding_fingerprint': row.binding_fingerprint,
            'packet_end': end, 'request_count': io.count, 'focus_requests': 2 * (
                len(roster._short_fixed) + len(roster._selection) + len(roster._flags))}


def read_current_home(program, session, *, guard, emit):
    """Return current content only after an owned, fresh native packet ends."""
    roster = program.roster
    _require(session is roster.session and session.packet_id is None
        and not session.connection_failed and not session.closed, 'reader_changed')
    guard()
    limits = Limits(max_requests=5000, max_seconds=1.15)
    io = ModuleWatchReads(session, limits, emit)
    start = session.begin(limits.max_requests, 1150)
    try:
        _check_root(io, program.root_checks, guard)
        guard()
        io.phase = 'home_route'
        program.route.check(io, guard=guard)
        first = _sample(roster, io, guard)
        guard()
        row = roster.rows[first.index]
        fast_enabled = program.enabled if program.enabled is not None and program.enabled.supports(row) else None
        fast_label = program.labels[first.index]
        io.phase = 'home_local_enabled'
        if fast_enabled is not None:
            local_enabled, enabled_key = fast_enabled.read(io, row, guard=guard)
        else:
            local_enabled, enabled_key = _current_local_enabled(io, row)
        guard()
        if fast_label is None:
            # Root, route and roster have their own final checks. The enabled
            # getter already checked its reads. Recheck only fresh label metadata.
            io.saved.clear()
            io.modules.clear()
            io.objects.clear()
            graph, selected, skin, text = _current_label(io, program, row)
            io.recheck()
            observation, = read_late_text_batch([(graph, text)], io=io)
            _require(observation['dependency_rechecks_complete'] is True, 'label_unverified')
            label_row = _Project.item(graph.describe(selected))
            label_skin = _Project.item(graph.describe(skin))
            label_item = _Project.item(graph.describe(text), text=True)
            value = observation['text']
        io.phase = 'home_final_owner'
        if fast_label is None:
            _require(graph.value(selected, '_skin', 'reference_wrapper') == skin['as3']
                and graph.value(skin, 'labelField', 'reference_wrapper') == text['as3'], 'selected_row_label_changed')
        if fast_enabled is not None:
            _require(fast_enabled.read(io, row, guard=guard) == (local_enabled, enabled_key),
                     'selected_row_enabled_changed')
        else:
            _require(io.read(*enabled_key) == bytes([local_enabled]), 'selected_row_enabled_changed')
        program.route.check(io, guard=guard)
        _check_root(io, program.root_checks, guard)
        # The text buffer can move during a menu animation. Resolve it after
        # the stable screen checks and still recheck current focus at the end.
        if fast_label is not None:
            guard()
            label = read_home_label(io, fast_label, focus_owner_slots=roster.focus_owner_slots, guard=guard)
            label_row, label_skin, label_item, value = label.row, label.skin, label.text_item, label.text
            _require(io.read(*enabled_key) == bytes([local_enabled]), 'selected_row_enabled_changed')
        _require(type(value) is str and 0 < len(value) <= 4096 and '\0' not in value, 'label_unverified')
        _require(_sample(roster, io, guard, reverse=True) == first, 'focus_changed')
        guard()
    except BaseException as error:
        if session.packet_id == start['packet_id'] and not session.connection_failed and not session.closed:
            sent = session.command_id - start['packet_id']
            superseded = isinstance(error, FenceRejected) and error.code == 'input_changed_before_packet'
            try:
                end = session.end_retry() if superseded else session.end()
            except PacketAnchorChanged:
                raise FenceRejected('home_input_superseded') from error
            _verify_packet(session, start, end, sent, roster.baseline_packet_id, allow_empty=True)
            if superseded:
                raise FenceRejected('home_input_superseded') from error
        raise
    end = session.end_retry()
    _verify_packet(session, start, end, io.count, roster.baseline_packet_id)
    guard()
    prepared = program.prepare(label_row, label_skin, label_item, value, local_enabled)
    return prepared, {'kind': 'verified_current_home_roster', 'complete': True,
        'baseline_packet_id': roster.baseline_packet_id, 'packet_start': start,
        'packet_end': end, 'request_count': io.count, 'row_count': len(roster.rows),
        'enrolled_label': fast_label is not None, 'enrolled_enabled': fast_enabled is not None}
