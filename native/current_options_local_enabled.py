"""Shared Options Traits lookup and same-packet selected local boolean.

This private compiler consumes the real cold IO already tied to the completed
fence. Cold fields select the slot layout only. A current value requires a new
read under both the selected stable vector slot and the current named slot.
"""
from dataclasses import dataclass

from native.as3_catalog import qualified_class_name
from native.current_cold_source_guard import _freeze, _same
from native.current_enabled_contract import _EnabledReads, _collect
from native.current_input_method_link import _same_item
from native.current_object_methods import _number


class OptionsLocalUnsupported(ValueError):
    pass


def _fail(reason):
    raise OptionsLocalUnsupported('current_options_local_' + reason)


class _SourceReads(_EnabledReads):
    def __init__(self, io):
        super().__init__(lambda *key: io.saved[key], lambda *key: io.modules[key],
                         io.session.module_base, current=lambda: None)
        self._string_header = None
        self.non_string_uses = set()

    def string(self, node, slot, expected=None, *, namespace_uri=False):
        # DomainReader.string reads only chars pointer, hash and length from
        # this header. A key used by any other parser must keep all 40 bytes.
        self._string_header = None if namespace_uri else (node, 40, slot, node, 40)
        try:
            return super().string(node, slot, expected, namespace_uri=namespace_uri)
        finally:
            self._string_header = None

    def read(self, *key):
        if key != self._string_header:
            self.non_string_uses.add(key)
        return super().read(*key)

    def qualified_class(self, read, **kwargs):
        def tagged(address, size, slot, owner, span):
            if size != 40 or owner != address or slot != kwargs['traits'] + 0xe0 or span != 40:
                return read(address, size, slot, owner, span)
            # qualified_class_name.text() consumes the pointer and length.
            self._string_header = (address, size, slot, owner, span)
            try:
                return read(*self._string_header)
            finally:
                self._string_header = None
        return qualified_class_name(tagged, **kwargs)



_ISSUER = object()
LOCAL_READS = 4


class _OptionsLocalSource:
    def __init__(self, issuer, descriptor, keys, dependencies):
        if issuer is not _ISSUER:
            _fail('private_source_required')
        self.descriptor = descriptor
        self.keys = keys
        self.dependencies = dependencies
        self._sealed = (self, descriptor, _freeze(keys), _freeze(dependencies))

    def require(self, descriptor):
        if (type(self) is not _OptionsLocalSource or type(self._sealed) is not tuple or
                len(self._sealed) != 4 or self._sealed[0] is not self or
                self.descriptor is not descriptor or self._sealed[1] is not descriptor or
                not _same(self.keys, self._sealed[2]) or not _same(self.dependencies, self._sealed[3])):
            _fail('source_definition_changed')


def _compiled_local_source(descriptor, report, program, literal):
    recipe = descriptor._recipe
    io = recipe._io
    if (descriptor._cold_prepared.scope != 'supported_options' or literal._original is not recipe or
            literal._io is not io or type(report) is not dict or report.get('candidate_count') != 1):
        _fail('exact_options_source_required')
    candidate, = report['candidates']
    details = candidate['details']
    if (candidate['root_class'], details['menu_state'], details['menu']['view_class']) != (
            'MainMenuApp', 'supported_options', 'components.panels::HMenuPanelThin'):
        _fail('options_root_or_view_disagrees')
    recorded = details['enabled_contract']
    focus = recorded['focus_item']
    s, owner, traits, display = _same_item(focus)
    focus_tuple = (s, owner, traits, display, 'components::HMenuGlowButton')
    original = recipe._fence._local_enabled
    if (type(original) is not tuple or len(original) != 5 or original[0] is not report or
            original[1] is not candidate or original[2] != 'supported_options' or original[3] != focus_tuple or
            type(original[4]) is not bytes or original[4] not in (b'\0', b'\1') or
            focus['class']['qualified_name'] != focus_tuple[-1]):
        _fail('cold_local_field_ownership_missing')
    old_bool = original[4] == b'\1'

    reads = _SourceReads(io)
    observed = _collect(reads, focus, local_value=True, _class_reader=reads.qualified_class)['local_enabled_evidence']
    if observed != recorded['local_enabled_evidence'] or observed['local_enabled'] is not old_bool:
        _fail('cold_lookup_replay_disagrees')
    field = observed['current_field']
    offset = field['binding']['offset_or_index']
    if (type(offset) is not int or not 0x90 <= offset < 4096 or
            (_number(field['address']), _number(field['owner_slot']), _number(field['expected_owner']),
             field['size'], field['span']) != (s + offset, owner, s, 1, offset + 1)):
        _fail('current_declared_slot_layout_disagrees')

    fixed = {}
    module = {}
    opaque = {}
    for role in literal._roles:
        for key in role.owners:
            opaque[key] = role.header
    for kind, args, raw, _, role in program:
        if kind == 'module' and role == 'fixed':
            for i, byte in enumerate(raw):
                address = args[0] + i
                if module.setdefault(address, byte) != byte:
                    _fail('lookup_module_alias_disagrees')
        elif kind == 'read' and role in ('fixed', 'literal_header_opaque4'):
            if role == 'literal_header_opaque4' and opaque.get(args) != raw:
                _fail('literal_header_role_disagrees')
            owned = fixed.setdefault(args[2:], {})
            for i, byte in enumerate(raw):
                if role == 'fixed' or not 24 <= i < 28:
                    address = args[0] + i
                    if owned.setdefault(address, byte) != byte:
                        _fail('fixed_owner_alias_disagrees')
    if any(module.get(rva+i) != byte
           for (rva, _), raw in reads.module_dependencies.items() for i, byte in enumerate(raw)):
        _fail('lookup_module_not_preserved')
    rewrites = {tuple(row['old_request']): tuple(row['stable_roster_request'])
                for row in recipe._base_recipe._rewrites}

    def fixed_read(key, raw, *, allow_opaque=False):
        target = rewrites.get(key, key)
        allow_opaque = allow_opaque and key not in reads.non_string_uses and opaque.get(target) == raw
        data = fixed.get(target[2:], {})
        for i, byte in enumerate(raw):
            if data.get(target[0] + i) != byte and not (allow_opaque and 24 <= i < 28):
                _fail('lookup_source_not_preserved')

    for key, raw in reads.dependencies.items():
        # The reusable operation is a Traits lookup followed by the one
        # instance field read. A new dependency on any other receiver byte,
        # including via an alias, requires a new per-row proof.
        address, size, _, expected_owner, _ = key
        instance_offset = address - s
        receiver_read = expected_owner == s or (0 <= instance_offset < 0x90)
        if receiver_read and not (address == s + offset and size == 1):
            _fail('unexpected_receiver_specific_lookup_dependency')
        fixed_read(key, raw, allow_opaque=True)
    keys = []
    vtable = None
    for row in descriptor._rows:
        if row.traits != traits or type(row.index) is not int or row.index != len(keys):
            _fail('heterogeneous_options_roster')
        # Exact original per-row instance layout; equality of a label or
        # qualified class name alone is insufficient for slot reuse.
        key = (row.as3, 8, row.stable_owner_slot, row.as3, 0x90)
        raw = io.saved[key]
        fixed_read(key, raw)
        if vtable is None:
            vtable = raw
        elif raw != vtable:
            _fail('heterogeneous_options_instance_vtable')
        keys.append(((row.as3 + offset, 1, row.stable_owner_slot, row.as3, offset + 1),
                     (row.as3 + offset, 1, row.named_owner_slot, row.as3, offset + 1)))
    selected = [row for row in descriptor._rows if (row.as3, row.traits, row.display) == (s, traits, display)]
    if len(selected) != 1 or selected[0].named_owner_slot != owner:
        _fail('source_receiver_not_original_selected')
    if not keys or vtable is None:
        _fail('empty_options_roster')
    return _OptionsLocalSource(_ISSUER, descriptor, tuple(keys),
        (len(reads.dependencies), len(reads.module_dependencies), offset, vtable))


def compile_local_source(descriptor, report, program, literal):
    try:
        return _compiled_local_source(descriptor, report, program, literal)
    except OptionsLocalUnsupported:
        raise
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as error:
        raise OptionsLocalUnsupported('current_options_local_source_unsupported:' + type(error).__name__) from error


@dataclass(frozen=True)
class _LocalSample:
    source: _OptionsLocalSource
    attempt: object
    nonce: object
    io: object
    packet: int
    index: int
    keys: tuple
    raw: bytes


def _read_local(source, attempt, nonce, io, packet, index):
    if (type(index) is not int or not 0 <= index < len(source.keys) or type(packet) is not int or
            io.session is not attempt.session or io.session.packet_id != packet or attempt.nonce is not nonce):
        _fail('new_selection_not_bound')
    keys = source.keys[index]
    first, second = (io.read(*key) for key in keys)
    if type(first) is not bytes or type(second) is not bytes or first not in (b'\0', b'\1') or first != second:
        _fail('current_boolean_or_owner_alias_disagrees')
    return _LocalSample(source, attempt, nonce, io, packet, index, keys, first)


def _late_local(sample):
    if any(sample.io.read(*key) != sample.raw for key in reversed(sample.keys)):
        _fail('late_selected_boolean_changed')


def _sealed_local(source, sample, attempt, nonce, io, packet, index):
    if (type(sample) is not _LocalSample or sample.source is not source or sample.attempt is not attempt or
            sample.nonce is not nonce or sample.io is not io or type(sample.packet) is not int or
            type(sample.index) is not int or sample.packet != packet or sample.index != index or
            sample.keys is not source.keys[index] or io.session.packet_id is not None or
            type(sample.raw) is not bytes or sample.raw not in (b'\0', b'\1') or
            any(io.saved.get(key) != sample.raw for key in sample.keys)):
        _fail('fresh_local_source_disagrees')
    _require_local_aliases(io, sample.keys[0][0], sample.raw[0])
    return sample.raw == b'\1'


def _require_local_aliases(io, address, selected):
    """Compare all data and implicit native anchors in the typed fresh ledger.

    The literal endpoint has already verified the ledger's types and exact
    native end. Native heap reads also certify the eight-byte owner slot;
    native object snapshots certify their vptr separately from field bytes.
    """
    def agree(offset, data):
        if 0 <= offset < len(data) and data[offset] != selected:
            _fail('selected_boolean_conflicting_alias')

    def agree_word(offset, word):
        if 0 <= offset < 8 and ((word >> (8*offset)) & 0xff) != selected:
            _fail('selected_boolean_conflicting_alias')

    for (start, _, slot, owner, _), raw in io.saved.items():
        agree(address-start, raw)
        agree_word(address-slot, owner)
    base = io.session.module_base
    for (rva, _), raw in io.modules.items():
        agree(address-base-rva, raw)
    for (start, vtable, _), values in io.objects.items():
        offset = address-start
        agree_word(offset, base+vtable)
        for (field, _), raw in values.items():
            agree(offset-field, raw)
