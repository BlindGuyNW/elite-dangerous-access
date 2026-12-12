"""Read a current TextField body last, without relaxing packet comparisons.

This is a pure research helper, not a collector CLI. The caller discovers the
addressless owner, named focus and TextField instance without reading its body,
then completes ``io.recheck()`` before calling ``read_late_text``. The helper
uses the same PacketReads/session, retains all earlier bytes, bypasses the
discovery cache and immediately rereads every dependency used in this slice.

The caller must still revalidate its root/owner chain, finish the native packet
and check the coordinator. A returned value is provisional, never speech-ready.
An exception invalidates the caller's whole candidate; do not retry on that io
or clear saved bytes. Separate packets may legitimately contain different text.
No process is opened and no game function, input or NVDA API is called here.
"""
from __future__ import annotations

import hashlib
import struct

from native.current_menu_probe import BUILD_ID, PacketReads, VT, number
from native.help_menu_probe import HelpPacket
from native.menu_watch_probe import _SourceBlocks
from elite_access.scenegraph import LAYOUT


def _pointer(value, role, *, alignment=8, nullable=False):
    if (type(value) is not int or value < 0 or value >= 2**64 or
            (not nullable and not value) or value % alignment):
        raise ValueError(f'late_text_{role}_pointer_invalid')
    return value


class _LateReads:
    """Retain exact bytes across keys, including differently scoped overlaps."""

    def __init__(self, io):
        self.io, self.limits = io, io.limits
        self.session = io.session
        self.packet_id = getattr(self.session, 'packet_id', None)
        if type(self.packet_id) is not int or self.packet_id <= 0:
            raise ValueError('late_text_native_packet_not_open')
        self.before_keys = set(io.saved)
        self.blocks, self.dependencies = _SourceBlocks(), {}
        self.stage = 'collection'
        for key, raw in io.saved.items():
            self._remember(key[0], raw)
        # Object snapshots also contain real sampled bytes. Do not synthesize
        # a vptr from their expected type argument.
        for (address, _vt, _fields), values in io.objects.items():
            for (offset, _size), raw in values.items():
                self._remember(address + offset, raw)

    def start_field(self):
        self._same_packet()
        # The byte ledger spans the entire exclusive batch. Only this field's
        # report and immediate-recheck set restart; earlier bytes stay guarded.
        self.before_keys = set(self.io.saved)
        self.dependencies = {}
        self.stage = 'collection'

    def _remember(self, address, raw):
        try:
            self.blocks.remember((address, len(raw)), raw)
        except ValueError as error:
            raise ValueError('late_text_overlapping_bytes_changed') from error

    def read(self, address, size, owner_slot, expected_owner, span):
        self._same_packet()
        key = (address, size, owner_slot, expected_owner, span)
        if (any(type(x) is not int for x in key) or
                min(address, owner_slot, expected_owner) <= 0 or
                not 1 <= size <= 4096 or not 1 <= span <= 1048576 or
                address < expected_owner or address + size > expected_owner + span or
                max(address + size, owner_slot + 8, expected_owner + span) >= 2**64):
            raise ValueError('late_text_read_bounds_invalid')
        # Invoke the actual checked base implementation, not WatchReads.read's
        # discovery cache. Budget accounting, request logging and saved-byte
        # comparison remain on the caller's original io.
        raw = PacketReads.read(self.io, *key)
        self._same_packet()
        self._remember(address, raw)
        row = self.dependencies.setdefault(key, {
            'collection_reads': 0, 'recheck_reads': 0,
            'previously_read_in_packet': key in self.before_keys,
            'sha256': hashlib.sha256(raw).hexdigest(),
        })
        row[self.stage + '_reads'] += 1
        return raw

    def _same_packet(self):
        if (self.io.session is not self.session or
                self.session.packet_id != self.packet_id):
            raise ValueError('late_text_native_packet_changed')

    def recheck(self):
        self.stage = 'recheck'
        self.io.phase = 'late_text_recheck'
        keys = tuple(self.dependencies)
        batch = getattr(self.io, 'batch_heap_recheck', None)
        if not callable(batch):
            for key in keys:
                self.read(*key)
            return
        # Queue only requests that this field has already read. An exception
        # still discards the candidate and invalidates any dispatched window.
        batch(keys, lambda key: self.read(*key),
              lambda: self.limits.max_requests - self.io.count, self._same_packet)

    def describe_dependencies(self):
        return [dict(address=hex(key[0]), size=key[1], owner_slot=hex(key[2]),
                     expected_owner=hex(key[3]), span=key[4], **value)
                for key, value in self.dependencies.items()]


def _body(menu, node, reader, *, allow_prefix=False):
    """The build-bound MenuPacket.text layout, with identities retained.

    Counts are full qwords. Like MenuPacket.text, remove only the final NUL of
    each paragraph, preserve all other characters and decode UTF-16 strictly.
    """
    display, slot = node['address'], node['owner_slot']
    view_slot = display + LAYOUT['textfield_view']
    view = menu.pointer(display, LAYOUT['textfield_view'], slot, 0xe8)
    document_slot = view + LAYOUT['view_document']
    document = menu.pointer(view, LAYOUT['view_document'], view_slot, 0x18)
    array_slot = document + LAYOUT['document_paragraphs']
    array, count = struct.unpack('<2Q', reader.read(
        array_slot, 16, document_slot, document, 0x28))
    maximum = reader.limits.max_paragraphs
    if count > maximum and (not allow_prefix or count > 256):
        raise ValueError('late_text_paragraph_count_limit')
    _pointer(array, 'paragraph_array', nullable=not count)
    sampled_count = min(count, maximum)
    stop_reason = 'late_text_paragraph_count_limit' if sampled_count < count else None
    raw = reader.read(array, sampled_count * 8, array_slot, array, sampled_count * 8) if sampled_count else b''
    paragraphs, parts, total = [], [], 0
    for index in range(sampled_count):
        paragraph = _pointer(struct.unpack_from('<Q', raw, index * 8)[0], 'paragraph')
        paragraph_slot = array + index * 8
        buffer, units = struct.unpack('<2Q', reader.read(
            paragraph, 16, paragraph_slot, paragraph, 16))
        if total + units > reader.limits.max_text_units:
            if allow_prefix:
                stop_reason = 'late_text_unit_count_limit'
                break
            raise ValueError('late_text_unit_count_limit')
        total += units
        _pointer(buffer, 'buffer', alignment=2, nullable=not units)
        encoded = reader.read(buffer, units * 2, paragraph, buffer, units * 2) if units else b''
        text = encoded.decode('utf-16-le', 'strict')
        terminated = text.endswith('\0')
        parts.append(text[:-1] if terminated else text)
        paragraphs.append({'index_zero_based': index, 'address': hex(paragraph),
            'owner_slot': hex(paragraph_slot), 'buffer': hex(buffer),
            'buffer_owner_slot': hex(paragraph), 'utf16_units': units,
            'bytes': len(encoded), 'sha256': hashlib.sha256(encoded).hexdigest(),
            'terminal_nul_removed': terminated})
    identity = {
        'display': hex(display), 'display_owner_slot': hex(slot),
        'view': hex(view), 'view_owner_slot': hex(view_slot),
        'document': hex(document), 'document_owner_slot': hex(document_slot),
        'paragraph_array': hex(array), 'paragraph_array_owner_slot': hex(array_slot),
        'paragraph_count': count, 'total_utf16_units': total, 'paragraphs': paragraphs,
    }
    if allow_prefix:
        identity['text_complete'] = stop_reason is None
        identity['text_stop_reason'] = stop_reason
    return ''.join(parts), identity


def read_late_text(packet, item, *, io):
    """Return provisional text from a current DiscoveryPacket text instance.

    ``item`` must be an instance already obtained by this packet with
    ``reference(..., text=True)`` (or its equivalent typed instance path).
    ``io.recheck()`` must have succeeded immediately before this late slice.
    The phase check catches missing ordering, not a fabricated proof of the
    caller's full recheck. The same native batch must remain open throughout.
    """
    return _read_late_text(packet, item, io=io)


def read_late_text_batch(items, *, io, allow_prefix=False):
    """Read all fields in one exclusive, same-packet late-text slice.

    The caller must finish metadata reads/rechecks first and perform no other
    reads or ledger mutation during this synchronous call. Every field still
    performs its own uncached reads and immediate dependency recheck. Only
    initialization of the cross-field byte ledger is shared. Each sampled
    dependency retains its owner, byte comparison and final native validation.
    Credits research can retain a marked prefix of whole paragraphs.
    """
    if (type(items) not in (list, tuple) or len(items) > 256
            or any(type(pair) not in (list, tuple) or len(pair) != 2 for pair in items)):
        raise ValueError('late_text_batch_items_invalid')
    if type(allow_prefix) is not bool:
        raise ValueError('late_text_batch_prefix_invalid')
    if not items:
        return []
    if io.phase != 'end_recheck':
        raise ValueError('late_text_prior_recheck_required')
    reader = _LateReads(io)
    return [_read_late_text(packet, item, io=io, reader=reader, allow_prefix=allow_prefix)
            for packet, item in items]


def _read_late_text(packet, item, *, io, reader=None, allow_prefix=False):
    if (getattr(packet, 'io', None) is not io or
            getattr(getattr(packet, 'menu', None), 'io', None) is not io):
        raise ValueError('late_text_packet_reader_mismatch')
    if io.phase != 'end_recheck':
        raise ValueError('late_text_prior_recheck_required')
    if (getattr(io.session, 'build_id', None) != BUILD_ID or
            getattr(io.session, 'module_base', None) != packet.base):
        raise ValueError('late_text_build_or_module_mismatch')
    io.limits.validate()
    identity = {key: _pointer(number(item[key]), key)
                for key in ('as3', 'owner_slot', 'traits', 'display')}
    known = getattr(packet, 'instances', {}).get(identity['as3'])
    if known is None or any(number(known[key]) != value for key, value in identity.items()):
        raise ValueError('late_text_item_not_current_packet_instance')
    old_node = packet.nodes.get(identity['display'])
    if old_node is None or old_node.get('vtable_rva') != VT['text'] or old_node.get('kind') != 'text':
        raise ValueError('late_text_node_not_current_textfield')
    if reader is None:
        reader = _LateReads(io)
    elif type(reader) is not _LateReads or reader.io is not io:
        raise ValueError('late_text_batch_reader_mismatch')
    reader.start_field()
    first_request = io.count + 1
    original_phase = io.phase
    try:
        io.phase = 'late_text_collection'
        current = HelpPacket(None, reader, packet.base)
        typed = current.instance(identity['as3'], identity['owner_slot'], expected=identity, text=True)
        node = current.nodes[identity['display']]
        if any(node[key] != old_node[key] for key in ('vtable_rva', 'parent', 'own_visible', 'bridge_index')):
            raise ValueError('late_text_display_changed_since_metadata')
        text, body_identity = _body(current.menu, node, reader, allow_prefix=allow_prefix)
        reader.recheck()
        dependencies = reader.describe_dependencies()
        return {'state': 'pending_native_packet_end', 'text': text, 'encoding': 'utf-16-le',
            'build_id': BUILD_ID, 'module_base': hex(packet.base),
            'native_packet_id': reader.packet_id,
            'instance': {**{key: hex(value) for key, value in identity.items()},
                         'instance_vtable_rva': hex(typed['instance_vtable_rva']),
                         'display_vtable_rva': hex(node['vtable_rva'])},
            'text_identity': body_identity, 'dependencies': dependencies,
            'dependency_rechecks_complete': all(row['recheck_reads'] == 1 for row in dependencies),
            'new_dependency_count': sum(not row['previously_read_in_packet'] for row in dependencies),
            'first_request_id': first_request, 'last_request_id': io.count,
            'caller_pre_recheck_required': True, 'native_packet_end_validated': False,
            'caller_chain_recheck_required': True, 'caller_coordinator_recheck_required': True,
            'atomic_snapshot': False, 'aba_excluded': False, 'generation': None,
            'global_input_target_verified': False, 'modal_order_verified': False,
            'object_lifetime': 'unproven', 'product_eligible': False}
    finally:
        io.phase = original_phase
