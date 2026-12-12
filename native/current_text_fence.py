"""An in-memory, same-reader recipe for freshly verifying late TextField paragraphs.

The caller supplies the completed cold packet's typed observations and the
actual exact-read ledger. Stable structure and native end remain caller gates.
The recipe follows the current array entries and their buffers. It compares both
current raw samples, the original paragraph byte multiset and the full text.
There is no loader for archived evidence and no direct process access here.
"""

from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
import hashlib
import struct

from elite_access.scenegraph import LAYOUT


def _fail(reason):
    raise ValueError('current_text_fence_' + reason)


def _address(value):
    address = int(value, 16) if isinstance(value, str) else value
    if type(address) is not int or not 0 < address < 1 << 47:
        _fail('address_invalid')
    return address


def current_text_exact_ranges(io):
    """Ranges read outside the heap ledger, including native object type guards."""
    base = io.session.module_base
    ranges = [(base + rva, base + rva + size) for rva, size in io.modules]
    for address, _vtable, fields in io.objects:
        ranges.append((address, address + 8))
        ranges.extend((address + offset, address + offset + size) for offset, size in fields)
    return tuple(ranges)


class _Ranges:
    """Track half-open intervals independently of native owner anchors."""

    def __init__(self, ranges):
        self.ranges = []
        for start, end in sorted(ranges):
            if not 0 < start < end <= 1 << 47:
                _fail('range_invalid')
            if self.ranges and start <= self.ranges[-1][1]:
                first, last = self.ranges[-1]
                self.ranges[-1] = (first, max(last, end))
            else:
                self.ranges.append((start, end))

    def overlaps(self, start, size):
        index = bisect_left(self.ranges, (start,))
        return ((index > 0 and self.ranges[index - 1][1] > start)
                or (index < len(self.ranges) and self.ranges[index][0] < start + size))


@dataclass(frozen=True)
class _Paragraph:
    header: tuple
    baseline_buffer: int
    units: int
    body: bytes

    def request(self, buffer):
        return buffer, self.units * 2, self.header[0], buffer, self.units * 2


@dataclass(frozen=True)
class _Field:
    text: str
    document_key: tuple
    array_key: tuple | None
    paragraphs: tuple


@dataclass(frozen=True)
class CurrentTextFence:
    baseline_packet_id: int
    baseline_saved: tuple
    baseline_other_exact_ranges: tuple
    baseline_exact_read_keys: frozenset
    fields: tuple

    @property
    def dynamic_keys(self):
        keys = {field.array_key for field in self.fields if field.array_key is not None}
        for field in self.fields:
            for paragraph in field.paragraphs:
                keys.add(paragraph.header)
                if paragraph.units:
                    keys.add(paragraph.request(paragraph.baseline_buffer))
        return frozenset(keys)

    @cached_property
    def protected_ranges(self):
        if (type(self.baseline_saved) is not tuple or type(self.baseline_other_exact_ranges) is not tuple
                or type(self.baseline_exact_read_keys) is not frozenset or type(self.fields) is not tuple
                or any(type(entry) is not tuple or type(entry[1]) is not bytes for entry in self.baseline_saved)):
            _fail('cold_recipe_shape_invalid')
        saved = dict(self.baseline_saved)
        arrays, headers, buffers = self._check_recipes(saved)
        fixed = list(self.baseline_other_exact_ranges)
        for address, size, slot, _owner, _span in saved.keys() - self.dynamic_keys:
            fixed.extend(((address, address + size), (slot, slot + 8)))
        fixed_ranges = _Ranges(fixed)
        self._check_separate(arrays, fixed_ranges, 'cold_array_alias')
        protected = _Ranges(fixed_ranges.ranges + arrays)
        self._check_separate(headers, protected, 'cold_header_alias')
        self._check_separate(buffers, _Ranges(protected.ranges + headers), 'cold_buffer_alias')
        return tuple(protected.ranges)

    @staticmethod
    def _check_separate(ranges, protected, reason):
        previous_end = 0
        for address, end in sorted(ranges):
            if address < previous_end or protected.overlaps(address, end - address):
                _fail(reason)
            previous_end = end

    def _check_recipes(self, saved):
        arrays, headers, buffers = [], [], []
        for field in self.fields:
            if type(field) is not _Field or type(field.paragraphs) is not tuple or type(field.text) is not str:
                _fail('cold_recipe_field_invalid')
            paragraphs = field.paragraphs
            array_key = field.array_key
            document_key = field.document_key
            if (type(document_key) is not tuple or len(document_key) != 5
                    or any(type(value) is not int for value in document_key)):
                _fail('cold_recipe_document_invalid')
            array_slot, length, view_slot, document, span = document_key
            document_raw = saved.get(document_key)
            if (array_slot != document + LAYOUT['document_paragraphs'] or length != 16 or span != 0x28
                    or view_slot % 8 or document % 8 or type(document_raw) is not bytes or len(document_raw) != 16):
                _fail('cold_recipe_document_invalid')
            document_array, count = struct.unpack('<2Q', document_raw)
            if count != len(paragraphs) or count > 64:
                _fail('cold_recipe_document_invalid')
            if not paragraphs:
                if array_key is not None or field.text != '':
                    _fail('cold_empty_recipe_invalid')
                continue
            if type(array_key) is not tuple or len(array_key) != 5 or any(type(value) is not int for value in array_key):
                _fail('cold_recipe_array_invalid')
            array, size, slot, owner, span = array_key
            array_raw = saved.get(array_key)
            if (array != owner or array != document_array or slot != array_slot
                    or array % 8 or slot % 8 or size != span or size != len(paragraphs) * 8
                    or type(array_raw) is not bytes or len(array_raw) != size):
                _fail('cold_recipe_array_invalid')
            arrays.append((array, array + size))
            parts = []
            for index, paragraph in enumerate(paragraphs):
                if type(paragraph) is not _Paragraph or type(paragraph.header) is not tuple:
                    _fail('cold_recipe_paragraph_invalid')
                address = struct.unpack_from('<Q', array_raw, index * 8)[0]
                header = (address, 16, array + index * 8, address, 16)
                buffer, units, body = paragraph.baseline_buffer, paragraph.units, paragraph.body
                if (not address or address % 8 or paragraph.header != header
                        or type(units) is not int or not 0 <= units <= 2048
                        or type(buffer) is not int or buffer < 0 or buffer % 2
                        or buffer + units * 2 >= 1 << 47 or (units and not buffer)
                        or saved.get(header) != struct.pack('<2Q', buffer, units)
                        or type(body) is not bytes or len(body) != units * 2
                        or units and saved.get(paragraph.request(buffer)) != body):
                    _fail('cold_recipe_paragraph_invalid')
                parts.append(body.decode('utf-16-le', 'strict').removesuffix('\0'))
                headers.append((address, address + 16))
                if units:
                    buffers.append((buffer, buffer + len(body)))
            if ''.join(parts) != field.text:
                _fail('cold_recipe_text_invalid')
        if not self.dynamic_keys.isdisjoint(self.baseline_exact_read_keys):
            _fail('cold_recipe_exact_role_overlap')
        return arrays, headers, buffers

    @property
    def request_count(self):
        return sum(1 + (2 if field.array_key else 0)
                   + sum(4 if p.units else 2 for p in field.paragraphs) for field in self.fields)

    @property
    def byte_count(self):
        return sum(16 + (field.array_key[1] * 2 if field.array_key else 0)
                   + sum(32 + len(p.body) * 2 for p in field.paragraphs) for field in self.fields)

    def matches_source(self, saved, baseline_packet_id, *, other_exact_ranges=()):
        """Check that the plan and prepared structure use the same cold bytes."""
        if (type(baseline_packet_id) is not int or baseline_packet_id != self.baseline_packet_id
                or saved != dict(self.baseline_saved)
                or tuple(sorted(set(other_exact_ranges))) != self.baseline_other_exact_ranges):
            return False
        try:
            self.protected_ranges
        except (AttributeError, IndexError, TypeError, ValueError, struct.error):
            return False
        return True

    def verify(self, read):
        """Return provisional text observations before the caller's native end.

        ``read(*request)`` must perform a real native read with the supplied
        owner anchor and account for that request in the enclosing deadline.
        """
        protected = _Ranges(self.protected_ranges)
        cold = dict(self.baseline_saved)
        current_ranges = []
        observed = []
        remaining_requests, remaining_bytes = self.request_count, self.byte_count

        def checked(key):
            nonlocal remaining_requests, remaining_bytes
            size = key[1]
            if remaining_requests <= 0 or size > remaining_bytes:
                _fail('current_read_budget_exceeded')
            remaining_requests -= 1
            remaining_bytes -= size
            raw = read(*key)
            if type(raw) is not bytes or len(raw) != size:
                _fail('current_read_size_invalid')
            return raw

        def reserve(address, size, reason):
            if protected.overlaps(address, size) or any(
                    address < end and start < address + size for start, end in current_ranges):
                _fail(reason)
            current_ranges.append((address, address + size))

        for field in self.fields:
            bodies, paragraphs, samples, headers = [], [], [], []
            array_changed = False
            if field.array_key is not None:
                array = checked(field.array_key)
                samples.append((field.array_key, array, 'array_changed_during_read'))
                array_changed = array != cold[field.array_key]
                for index in range(len(field.paragraphs)):
                    address = struct.unpack_from('<Q', array, index * 8)[0]
                    if not address or address % 8 or address + 16 >= 1 << 47:
                        _fail('current_paragraph_pointer_invalid')
                    reserve(address, 16, 'current_paragraph_alias')
                    headers.append((address, 16, field.array_key[0] + index * 8, address, 16))
            original_tree_equal = not array_changed
            lengths = Counter(paragraph.units for paragraph in field.paragraphs)
            for header_key, paragraph in zip(headers, field.paragraphs):
                header = checked(header_key)
                samples.append((header_key, header, 'header_changed_during_read'))
                buffer, units = struct.unpack('<2Q', header)
                # Raw multiset equality implies identical length counts. Check
                # each length before dereferencing a new buffer or spending bytes.
                if lengths[units] <= 0:
                    _fail('body_length_changed')
                lengths[units] -= 1
                if buffer % 2 or buffer + units * 2 >= 1 << 47 or (units and not buffer):
                    _fail('buffer_invalid')
                body = b''
                address = header_key[0]
                if units:
                    size = units * 2
                    reserve(buffer, size, 'current_buffer_alias')
                    body_key = (buffer, size, address, buffer, size)
                    body = checked(body_key)
                    samples.append((body_key, body, 'body_changed_during_read'))
                bodies.append(body)
                original_tree_equal = original_tree_equal and header == cold[paragraph.header] and body == paragraph.body
                paragraphs.append({'address': hex(address), 'buffer': hex(buffer),
                                   'paragraph_relocated': address != paragraph.header[0],
                                   'buffer_relocated': buffer != paragraph.baseline_buffer,
                                   'utf16_units': units, 'sha256': hashlib.sha256(body).hexdigest()})
            for key, raw, reason in samples:
                if checked(key) != raw:
                    _fail(reason)
            if checked(field.document_key) != cold[field.document_key]:
                _fail('document_changed_during_read')
            if Counter(bodies) != Counter(paragraph.body for paragraph in field.paragraphs):
                _fail('body_content_changed')
            text = ''.join(body.decode('utf-16-le', 'strict').removesuffix('\0') for body in bodies)
            if text != field.text:
                _fail('reconstructed_text_changed')
            observed.append({'text': text, 'paragraphs': paragraphs, 'paragraph_array_changed': array_changed,
                             'canonical_text_equal': True, 'raw_paragraph_multiset_equal': True,
                             'current_reread_raw_equal': True, 'original_tree_bytes_equal': original_tree_equal})
        if remaining_requests or remaining_bytes:
            _fail('current_read_budget_disagrees')
        return tuple(observed)


def compile_current_text_fence(saved, *, exact_read_keys, late_observations, baseline_packet_id,
                               other_exact_ranges=()):
    """Classify only exclusively typed, cold-rechecked array, header and body reads.

    ``exact_read_keys`` must contain every heap read used by another semantic
    role, even when its exact key is also read by a late observation. Include
    actual object/module byte intervals and their owners in other_exact_ranges.
    All saved keys outside the returned dynamic_keys stay in the exact fence.
    """
    if type(baseline_packet_id) is not int or baseline_packet_id <= 0:
        _fail('cold_packet_id_invalid')
    if any(type(raw) is not bytes for raw in saved.values()):
        _fail('cold_source_bytes_invalid')
    exact_keys = set(exact_read_keys)
    if not exact_keys.issubset(saved):
        _fail('exact_ledger_inconsistent')
    fields, dynamic = [], set()

    def claim(key, proof):
        raw = saved.get(key)
        if (key in dynamic or key in exact_keys or type(raw) is not bytes or len(raw) != key[1]
                or proof is None or proof.get('collection_reads') != 1 or proof.get('recheck_reads') != 1
                or proof.get('previously_read_in_packet') is not False
                or proof.get('sha256') != hashlib.sha256(raw).hexdigest()):
            _fail('cold_dynamic_proof_invalid')
        dynamic.add(key)
        return raw

    for observation in late_observations:
        if (observation.get('state') != 'pending_native_packet_end'
                or observation.get('encoding') != 'utf-16-le'
                or observation.get('native_packet_id') != baseline_packet_id
                or observation.get('dependency_rechecks_complete') is not True
                or not isinstance(observation.get('text'), str)):
            _fail('cold_text_proof_invalid')
        text_identity = observation['text_identity']
        paragraphs = text_identity['paragraphs']
        if (type(text_identity['paragraph_count']) is not int
                or text_identity['paragraph_count'] != len(paragraphs) or len(paragraphs) > 64):
            _fail('cold_paragraph_count_invalid')
        display = _address(text_identity['display'])
        display_slot = _address(text_identity['display_owner_slot'])
        view = _address(text_identity['view'])
        view_slot = _address(text_identity['view_owner_slot'])
        document = _address(text_identity['document'])
        document_slot = _address(text_identity['document_owner_slot'])
        array = _address(text_identity['paragraph_array']) if paragraphs else 0
        array_slot = _address(text_identity['paragraph_array_owner_slot'])
        proof = {(_address(row['address']), row['size'], _address(row['owner_slot']),
                  _address(row['expected_owner']), row['span']): row for row in observation['dependencies']}
        if len(proof) != len(observation['dependencies']):
            _fail('cold_dependency_duplicate')
        if (display != _address(observation['instance']['display'])
                or view_slot != display + LAYOUT['textfield_view']
                or document_slot != view + LAYOUT['view_document']
                or array_slot != document + LAYOUT['document_paragraphs']):
            _fail('cold_text_owner_chain_invalid')
        header_values = (
            ((view_slot, 8, display_slot, display, 0xe8), struct.pack('<Q', view)),
            ((document_slot, 8, view_slot, view, 0x18), struct.pack('<Q', document)),
        )
        for key, expected in header_values:
            if key not in proof or saved.get(key) != expected:
                _fail('cold_text_owner_bytes_invalid')
        document_key = (array_slot, 16, document_slot, document, 0x28)
        document_value = saved.get(document_key)
        if (document_key not in proof or type(document_value) is not bytes or len(document_value) != 16
                or int.from_bytes(document_value[8:], 'little') != len(paragraphs)
                or paragraphs and int.from_bytes(document_value[:8], 'little') != array):
            _fail('cold_document_bytes_invalid')
        array_key = (array, len(paragraphs) * 8, array_slot, array, len(paragraphs) * 8)
        array_raw = claim(array_key, proof.get(array_key)) if paragraphs else b''
        recipes, pieces = [], []
        for index, row in enumerate(paragraphs):
            address = _address(row['address'])
            slot = _address(row['owner_slot'])
            if (row['index_zero_based'] != index or slot != array + index * 8
                    or slot % 8 or address % 8 or _address(row['buffer_owner_slot']) != address
                    or array_raw[index * 8:index * 8 + 8] != struct.pack('<Q', address)):
                _fail('cold_paragraph_ownership_invalid')
            header = address, 16, slot, address, 16
            buffer, units = struct.unpack('<2Q', claim(header, proof.get(header)))
            if (units != row['utf16_units'] or not 0 <= units <= 2048 or buffer % 2
                    or buffer + units * 2 >= 1 << 47 or (units and not buffer)
                    or hex(buffer) != row['buffer'] or row['bytes'] != units * 2):
                _fail('cold_paragraph_header_invalid')
            body_key = buffer, units * 2, address, buffer, units * 2
            body = claim(body_key, proof.get(body_key)) if units else b''
            if row['sha256'] != hashlib.sha256(body).hexdigest():
                _fail('cold_paragraph_body_invalid')
            pieces.append(body.decode('utf-16-le', 'strict').removesuffix('\0'))
            recipes.append(_Paragraph(header, buffer, units, body))
        if (sum(p.units for p in recipes) != text_identity['total_utf16_units']
                or ''.join(pieces) != observation['text']):
            _fail('cold_reconstructed_text_invalid')
        fields.append(_Field(observation['text'], document_key, array_key if paragraphs else None, tuple(recipes)))

    baseline_other_exact_ranges = tuple(sorted(set(other_exact_ranges)))
    plan = CurrentTextFence(baseline_packet_id, tuple(saved.items()), baseline_other_exact_ranges,
                            frozenset(exact_keys), tuple(fields))
    plan.protected_ranges
    return plan
