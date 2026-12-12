"""Retain same-screen, per-Traits lookup evidence for the local Home boolean.

The selected row is supplied by the caller's fresh Home roster. Its declared
getter and owned byte are rechecked. No VM dispatch or activation is observed.
"""
from dataclasses import dataclass
import struct

from native.current_enabled_contract import _EnabledReads, _accessor_shape, _collect, _direct_property
from native.current_enabled_local_value import _read_local_enabled
from native.current_home_route import _ColdRoute
from native.current_input_method_link import _resolve, _same_item
from native.current_menu_probe import BUILD_ID, identity_key, number
from native.current_object_methods import _containers
from native.current_read_fence import CurrentReadFence
from native.current_root_name_counter_fence import _same_cold_candidate
from native.home_discovery import ROW_CLASSES
from native.module_watch import ModuleWatchReads


_CATALOG = '_home_enabled_catalog'
_ENROLL_PHASE = 'home_enabled_enrollment'


def _require(condition, reason):
    if not condition:
        raise ValueError('current_home_fast_enabled_' + reason)


def _class_key(item):
    name, traits = item['class']['qualified_name'], number(item['traits'])
    _require(name in ROW_CLASSES, 'unsupported_class')
    return name, traits


def _rows(details):
    rows = details['artifacts']['home-summary.json']['controls']
    _require(type(rows) is list and 0 < len(rows) <= 32, 'roster_shape')
    identities = [_same_item(row) for row in rows]
    _require(len({row[0] for row in identities}) == len(rows), 'roster_duplicate')
    return rows


def collect_home_enabled(io, candidate):
    """Enroll previously unvisited classes inside the caller's cold packet.

    The registered reader still owns its global uncached dependency recheck
    and native packet End, including the reads added by this helper.
    """
    details = candidate['details']
    if details.get('menu_state') != 'supported_home':
        return None
    session, packet, phase = io.session, io.session.packet_id, io.phase

    def current():
        _require(type(packet) is int and packet > 0 and session is io.session and session.packet_id == packet
                 and session.build_id == BUILD_ID and io.phase == _ENROLL_PHASE, 'cold_packet_required')

    try:
        io.phase = _ENROLL_PHASE
        current()
        selected = details['enabled_contract']
        _require(selected['native_packet_id'] == packet and selected['all_helper_callback_dependencies_rechecked'] is True,
                 'cold_selected_enabled_missing')
        enrolled = {_class_key(selected['focus_item'])}
        evidence = []
        for row in _rows(details):
            key = _class_key(row)
            if key in enrolled:
                continue
            view = _EnabledReads(io.read, io.module_read, session.module_base, current=current,
                                 namespace_io=io if type(io) is ModuleWatchReads else None)
            observed = _collect(view, row, local_value=True)
            evidence.append({'row_as3': row['as3'], 'proof': {name: observed[name] for name in
                ('public_enabled_rows', 'method_table', 'getter', 'getter_direct_field', 'local_enabled_evidence')}})
            enrolled.add(key)
        current()
        catalog = {'packet_id': packet, 'other_classes': evidence}
        details[_CATALOG] = catalog
        return catalog
    finally:
        io.phase = phase


@dataclass(frozen=True)
class _Layout:
    key: tuple
    exemplar: int
    offset: int
    heap: tuple
    modules: tuple
    namespace_header: tuple | None = None
    namespace_min_used: int = 0


def _compile_layout(io, row, proof):
    cold = _ColdRoute(io, compact_body=True)
    instance, owner_slot, traits, _display = _same_item(row)
    view = _EnabledReads(cold.read, cold.module, io.session.module_base, current=lambda: None)
    chain = _containers(view, traits, instance)
    getters, _setter = _accessor_shape(proof['public_enabled_rows'], chain)
    getter, consumed = proof['getter'], proof['getter_direct_field']
    symbol, uri = _direct_property(getter)
    dispatch = getter['dispatch']
    declaration = dispatch['declaration']
    qname = _resolve(view, declaration, [(symbol, '_enabled', 1, uri)])['_enabled']
    _require(qname == consumed['qname'], 'cold_getter_qname_disagrees')
    local = _read_local_enabled(view, chain, row, getters, getter, consumed)
    _require(local == proof['local_enabled_evidence'], 'cold_local_lookup_disagrees')
    field = local['current_field']
    offset = field['binding']['offset_or_index']
    _require(type(offset) is int and 0x90 <= offset < 4096 and type(local['local_enabled']) is bool
             and io.saved.get((instance + offset, 1, owner_slot, instance, offset + 1)) == bytes([local['local_enabled']]),
             'cold_owned_byte_missing')

    # Native lookup selected a current public slot. Tie every admissible
    # accessor alias to the exact Value before enrolling the getter body.
    method = {'value_address': dispatch['metadata_index_value_address'],
              'value_hex': dispatch['metadata_index_value_hex'], 'declaring_traits': dispatch['declaring_traits'],
              'abc_file': declaration['abc_file'], 'abc_file_owner_slot': declaration['abc_file_owner_slot'],
              'method_id': dispatch['method_id'], 'original_body': getter['original_body'],
              'original_abc': getter['original_file']}
    table, values = (number(proof['method_table'][name]) for name in ('address', 'values'))
    returned_table = cold.word(traits + 0xb8, 8, instance + 0x28, traits, 0xf0)
    _require(returned_table == table and number(method['value_address']) == values + 32 * dispatch['metadata_index']
             and all(item['offset_or_index'] == dispatch['metadata_index'] for item in getters),
             'cold_method_dispatch_disagrees')
    cold.method(traits, instance, method)
    cold.declaring_file(method)
    cold.original_body(method)
    _require(0 < len(cold.heap) <= 128 and 0 < len(cold.modules) <= 24, 'compact_layout_limit')
    lookup = qname['namespace_lookup']
    table, slot = number(lookup['table']), number(lookup['owner_slot'])
    namespace_header = table, 16, slot, table, 16
    namespace_min_used = len(lookup['entries'])
    _require(lookup['state'] == 'matched' and 1 <= namespace_min_used <= lookup['used']
             and cold.heap.get(namespace_header) == struct.pack('<2Q', lookup['used'], lookup['mask']),
             'cold_namespace_header_missing')
    return _Layout(_class_key(row), instance, offset, tuple(cold.heap.items()), tuple(cold.modules.items()),
                   namespace_header, namespace_min_used)


@dataclass(frozen=True)
class HomeFastEnabled:
    session: object
    packet: int
    base: int
    rows: tuple
    layouts: tuple

    def supports(self, row):
        """Check enrollment before issuing any native request."""
        try:
            key = _class_key(row)
            return (_same_item(row), key) in self.rows and any(layout.key == key for layout in self.layouts)
        except (AttributeError, KeyError, TypeError, ValueError):
            return False

    def read(self, io, row, *, guard=lambda: None):
        """Return the current canonical boolean and exact selected-row key."""
        session, fresh = io.session, io.session.packet_id

        def current():
            guard()
            _require(session is self.session and type(fresh) is int and fresh > self.packet
                     and fresh == session.packet_id and session.module_base == self.base and session.build_id == BUILD_ID
                     and not session.closed and not session.connection_failed and io.phase != 'discovery',
                     'fresh_packet_required')

        current()
        selected = _same_item(row)
        instance, owner, traits, _display = selected
        key = _class_key(row)
        _require(self.supports(row), 'row_not_enrolled')
        layout, = (layout for layout in self.layouts if layout.key == key)
        traits_bytes = io.read(instance + 0x28, 8, owner, instance, 0x90)
        _require(type(traits_bytes) is bytes and traits_bytes == struct.pack('<Q', traits), 'row_traits_changed')
        # The transport needs the live, rebased keys for pipeline dispatch.
        mapped = {}
        for original, value in layout.heap:
            address, size, anchor, parent, span = original
            live_anchor = instance + 0x28 if anchor == layout.exemplar + 0x28 else anchor
            request = address, size, live_anchor, parent, span
            comparison = value, original == layout.namespace_header
            _require(mapped.setdefault(request, comparison) == comparison, 'lookup_anchor_alias_conflict')

        def compare_live(request):
            expected, namespace_header = mapped[request]
            if namespace_header:
                # A lookup uses the mask and the verified chain entries.
                # Unrelated names can change the total occupancy at any time.
                raw = io.call('read', list(request), lambda: session.read(*request))
                _require(type(raw) is bytes and len(raw) == 16, 'namespace_header_width')
                used, mask = struct.unpack('<2Q', raw)
                _require(raw[8:] == expected[8:] and layout.namespace_min_used <= used <= mask + 1,
                         'namespace_header_changed')
            else:
                raw = io.read(*request)
                _require(type(raw) is bytes and raw == expected, 'lookup_anchor_changed')

        exact_keys = tuple(sorted(
            (request for request, (_expected, is_ns) in mapped.items() if not is_ns),
            key=lambda request: (min(request[0], request[2]), request[0]),
        ))
        namespace_keys = tuple(sorted(
            (request for request, (_expected, is_ns) in mapped.items() if is_ns),
            key=lambda request: (min(request[0], request[2]), request[0]),
        ))
        batch = getattr(io, 'batch_heap_recheck', None)
        if callable(batch) and exact_keys:
            batch(exact_keys, compare_live, lambda: len(exact_keys), current)
        else:
            for request in exact_keys:
                current()
                compare_live(request)
        for request in namespace_keys:
            current()
            compare_live(request)
        module_expected = dict(sorted(layout.modules, key=lambda item: item[0][0]))
        batch_module = getattr(io, 'batch_module_recheck', None)
        if callable(batch_module) and len(module_expected) >= 2:
            def check_module(request):
                raw = io.module_read(*request)
                _require(type(raw) is bytes and raw == module_expected[request], 'lookup_abi_changed')

            batch_module(tuple(module_expected), check_module, lambda: len(module_expected), current)
        else:
            for request, value in module_expected.items():
                current()
                raw = io.module_read(*request)
                _require(type(raw) is bytes and raw == value, 'lookup_abi_changed')
        current()
        field = instance + layout.offset, 1, owner, instance, layout.offset + 1
        raw = io.read(*field)
        _require(type(raw) is bytes and raw in (b'\0', b'\1'), 'noncanonical_enabled')
        current()
        return raw == b'\1', field


def compile_home_enabled(io, report, fence):
    """Compile only against the completed current Home packet's owned ledger."""
    try:
        candidate = _same_cold_candidate(io, report)
        session, packet = io.session, io.module_packet_id
        _require(type(io) is ModuleWatchReads and candidate is not None and type(fence) is CurrentReadFence
                 and fence.session is session and not fence.retired and fence.baseline_packet_id == packet
                 and session.packet_id is None and not session.closed and not session.connection_failed
                 and report['packet_end']['validated'] is True and report['packet_end']['pending'] is False
                 and report['complete'] is True and report['build_id'] == session.build_id == BUILD_ID
                 and number(report['module_base']) == session.module_base == fence.base
                 and identity_key(report['game']) == identity_key(session.game) == fence.identity,
                 'cold_packet_invalid')
        details = candidate['details']
        _require(candidate['root_class'] == 'MainMenuApp' and candidate['target_mask_and_gate_pass'] is True
                 and details['menu_state'] == 'supported_home' and details['named_and_content_focus_agree'] is True,
                 'cold_scope_invalid')
        items = _rows(details)
        selected_proof = details['enabled_contract']
        _require(selected_proof['native_packet_id'] == packet
                 and selected_proof['all_helper_callback_dependencies_rechecked'] is True, 'cold_selected_proof_invalid')
        selected = _same_item(selected_proof['focus_item'])
        _require(selected == _same_item(details['named_focus']['current_focus']), 'cold_selection_disagrees')
        selected_row, = (row for row in items if _same_item(row)[0] == selected[0])
        # Named focus and display roster can have distinct valid owner slots.
        _require(_same_item(selected_row)[2:] == selected[2:]
                 and _class_key(selected_row) == _class_key(selected_proof['focus_item']), 'cold_selected_row_disagrees')
        layouts = [_compile_layout(io, selected_proof['focus_item'], selected_proof)]
        catalog = details.get(_CATALOG)
        if catalog is not None:
            _require(catalog['packet_id'] == packet, 'cold_catalog_packet_disagrees')
            for entry in catalog['other_classes']:
                row, = (row for row in items if row['as3'] == entry['row_as3'])
                layouts.append(_compile_layout(io, row, entry['proof']))
        rows = tuple((_same_item(row), _class_key(row)) for row in items)
        _require({layout.key for layout in layouts} <= {row[1] for row in rows}
                 and len({layout.key for layout in layouts}) == len(layouts), 'cold_class_coverage_missing')
        return HomeFastEnabled(session, packet, session.module_base, rows, tuple(layouts))
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError, struct.error):
        return None
