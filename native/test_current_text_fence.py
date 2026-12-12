import hashlib
import struct
import unittest
from dataclasses import replace

from elite_access.scenegraph import LAYOUT
from native.current_text_fence import compile_current_text_fence


class CurrentTextFenceTests(unittest.TestCase):
    def setUp(self):
        self.display, self.display_slot = 0x1000, 0x2000
        self.view, self.document, self.array = 0x3000, 0x4000, 0x5000
        self.paragraph, self.buffer = 0x6000, 0x7000
        self.current_buffer = 0x8000
        self.text = 'Exit to main menu'
        self.body = (self.text + '\0').encode('utf-16-le')
        self.units = len(self.body) // 2
        self.make_source(self.body)

    def make_source(self, *bodies):
        self.header = (self.paragraph, 16, self.array, self.paragraph, 16)
        self.body_key = self.buffer_request(self.buffer)
        view_slot = self.display + LAYOUT['textfield_view']
        document_slot = self.view + LAYOUT['view_document']
        array_slot = self.document + LAYOUT['document_paragraphs']
        array_size = len(bodies) * 8
        self.array_key = (self.array, array_size, array_slot, self.array, array_size)
        self.document_key = (array_slot, 16, document_slot, self.document, 0x28)
        pointers = tuple(self.paragraph + index * 0x100 for index in range(len(bodies)))
        self.saved = {
            (view_slot, 8, self.display_slot, self.display, 0xe8): struct.pack('<Q', self.view),
            (document_slot, 8, view_slot, self.view, 0x18): struct.pack('<Q', self.document),
            self.document_key: struct.pack('<2Q', self.array, len(bodies)),
            self.array_key: struct.pack(f'<{len(pointers)}Q', *pointers),
        }
        paragraphs, late = [], {self.array_key}
        for index, (address, body) in enumerate(zip(pointers, bodies)):
            buffer = self.buffer + index * 0x100
            units = len(body) // 2
            slot = self.array + index * 8
            header_key = (address, 16, slot, address, 16)
            self.saved[header_key] = struct.pack('<2Q', buffer, units)
            late.add(header_key)
            if units:
                key = (buffer, len(body), address, buffer, len(body))
                self.saved[key] = body
                late.add(key)
            paragraphs.append({'index_zero_based': index, 'address': hex(address), 'owner_slot': hex(slot),
                'buffer': hex(buffer), 'buffer_owner_slot': hex(address), 'utf16_units': units,
                'bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest()})
        self.observation = dict(state='pending_native_packet_end', encoding='utf-16-le',
            native_packet_id=1, dependency_rechecks_complete=True,
            text=''.join(body.decode('utf-16-le').removesuffix('\0') for body in bodies),
            instance={'display': hex(self.display)}, text_identity={
                'display': hex(self.display), 'display_owner_slot': hex(self.display_slot),
                'view': hex(self.view), 'view_owner_slot': hex(view_slot),
                'document': hex(self.document), 'document_owner_slot': hex(document_slot),
                'paragraph_array': hex(self.array), 'paragraph_array_owner_slot': hex(array_slot),
                'paragraph_count': len(bodies), 'total_utf16_units': sum(len(body) // 2 for body in bodies),
                'paragraphs': paragraphs},
            dependencies=[dict(address=hex(address), size=size, owner_slot=hex(slot),
                expected_owner=hex(owner), span=span, collection_reads=1, recheck_reads=1,
                previously_read_in_packet=key not in late,
                sha256=hashlib.sha256(raw).hexdigest()) for key, raw in self.saved.items()
                for address, size, slot, owner, span in (key,)])

    def buffer_request(self, address, paragraph=None):
        return address, len(self.body), paragraph or self.paragraph, address, len(self.body)

    def compile(self, *, extra_exact=(), **kwargs):
        return compile_current_text_fence(self.saved, baseline_packet_id=1,
            exact_read_keys={self.document_key, *extra_exact}, late_observations=[self.observation], **kwargs)

    def reader(self, values, *, paragraph=None):
        address = paragraph or self.paragraph
        header_key = (address, 16, self.array, address, 16)
        expected = ((self.array_key, header_key, self.buffer_request(self.current_buffer, address)) * 2
                    + (self.document_key,))
        requests = []

        def read(*key):
            self.assertEqual(key, expected[len(requests)])
            requests.append(key)
            return next(values)

        return read, requests

    def samples(self, header, body, *, array=None, second_array=None, second_header=None, second_body=None,
                document=None):
        array = self.saved[self.array_key] if array is None else array
        return iter((array, header, body,
                     array if second_array is None else second_array,
                     header if second_header is None else second_header,
                     body if second_body is None else second_body,
                     self.saved[self.document_key] if document is None else document))

    def test_relocated_identical_current_body_uses_current_owner_and_both_samples(self):
        plan = self.compile()
        self.assertEqual(plan.dynamic_keys, {self.array_key, self.header, self.body_key})
        self.assertEqual(plan.request_count, 7)
        self.assertEqual(plan.byte_count, 64 + len(self.body) * 2)
        header = struct.pack('<2Q', self.current_buffer, self.units)
        read, requests = self.reader(self.samples(header, self.body))
        proof = plan.verify(read)
        self.assertEqual(len(requests), plan.request_count)
        self.assertNotIn(self.body_key, requests)
        self.assertEqual(proof[0]['text'], self.text)
        self.assertEqual(proof[0]['paragraphs'][0]['buffer'], hex(self.current_buffer))
        self.assertTrue(proof[0]['paragraphs'][0]['buffer_relocated'])
        self.assertFalse(proof[0]['original_tree_bytes_equal'])

    def test_identical_address_and_bytes_are_reported_without_relocation(self):
        plan = self.compile()
        proof = plan.verify(lambda *key: self.saved[key])
        self.assertFalse(proof[0]['paragraphs'][0]['buffer_relocated'])
        self.assertTrue(proof[0]['original_tree_bytes_equal'])

    def test_relocated_paragraph_uses_its_current_array_owner_and_never_reads_old_header(self):
        plan = self.compile()
        address = self.paragraph + 0x100
        header = struct.pack('<2Q', self.current_buffer, self.units)
        read, requests = self.reader(self.samples(header, self.body, array=struct.pack('<Q', address)),
                                     paragraph=address)
        proof, = plan.verify(read)
        self.assertTrue(proof['paragraph_array_changed'])
        self.assertTrue(proof['paragraphs'][0]['paragraph_relocated'])
        self.assertFalse(proof['original_tree_bytes_equal'])
        self.assertNotIn(self.header, requests)

    def test_reordered_empty_and_cr_paragraphs_keep_exact_raw_multiset_and_full_text(self):
        self.make_source(self.body, b'\r\0', b'\0\0')
        plan = self.compile()
        first, second, third = plan.fields[0].paragraphs
        hot = dict(self.saved)
        hot[self.array_key] = struct.pack('<3Q', first.header[0], third.header[0], second.header[0])
        hot[(*third.header[:2], second.header[2], *third.header[3:])] = self.saved[third.header]
        hot[(*second.header[:2], third.header[2], *second.header[3:])] = self.saved[second.header]
        proof, = plan.verify(lambda *key: hot[key])
        self.assertEqual(proof['text'], self.text + '\r')
        self.assertTrue(proof['paragraph_array_changed'])
        self.assertFalse(proof['original_tree_bytes_equal'])

    def test_same_addresses_with_reordered_raw_bodies_are_not_original_byte_equality(self):
        self.make_source(self.body, b'\r\0', b'\0\0')
        plan = self.compile()
        _, second, third = plan.fields[0].paragraphs
        hot = dict(self.saved)
        hot[second.request(second.baseline_buffer)] = third.body
        hot[third.request(third.baseline_buffer)] = second.body
        proof, = plan.verify(lambda *key: hot[key])
        self.assertFalse(proof['paragraph_array_changed'])
        self.assertFalse(any(p['buffer_relocated'] or p['paragraph_relocated'] for p in proof['paragraphs']))
        self.assertFalse(proof['original_tree_bytes_equal'])

    def test_same_raw_multiset_without_same_ordered_text_is_rejected(self):
        self.make_source(b'A\0', b'B\0')
        plan = self.compile()
        first, second = plan.fields[0].paragraphs
        hot = dict(self.saved)
        hot[first.request(first.baseline_buffer)] = second.body
        hot[second.request(second.baseline_buffer)] = first.body
        with self.assertRaisesRegex(ValueError, 'reconstructed_text_changed'):
            plan.verify(lambda *key: hot[key])

    def test_same_text_without_same_raw_multiset_is_rejected(self):
        self.make_source(b'A\0', b'B\0\0\0')
        plan = self.compile()
        hot = dict(self.saved)
        for paragraph, body in zip(plan.fields[0].paragraphs, (b'A\0\0\0', b'B\0')):
            address, buffer = paragraph.header[0], paragraph.baseline_buffer
            hot[paragraph.header] = struct.pack('<2Q', buffer, len(body) // 2)
            hot[(buffer, len(body), address, buffer, len(body))] = body
        with self.assertRaisesRegex(ValueError, 'body_content_changed'):
            plan.verify(lambda *key: hot[key])

    def test_current_array_and_final_document_header_are_reread_exactly(self):
        plan = self.compile()
        header = struct.pack('<2Q', self.current_buffer, self.units)
        for key, expected in (('second_array', 'array_changed_during_read'),
                              ('document', 'document_changed_during_read')):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, expected):
                bad = bytes(8 if key == 'second_array' else 16)
                read, _ = self.reader(self.samples(header, self.body, **{key: bad}))
                plan.verify(read)

    def test_duplicate_or_protected_current_paragraph_address_is_rejected_before_read(self):
        self.make_source(b'A\0', b'B\0')
        plan = self.compile()
        for address in (self.paragraph, self.document_key[0]):
            calls = []

            def read(*key):
                calls.append(key)
                return struct.pack('<2Q', self.paragraph, address)

            with self.subTest(address=address), self.assertRaisesRegex(ValueError, 'current_paragraph_alias'):
                plan.verify(read)
            self.assertEqual(calls, [self.array_key])

    def test_plan_keeps_immutable_cold_samples_and_checks_packet_identity(self):
        ranges = ((0x9000, 0x9008), (0xa000, 0xa008))
        plan = self.compile(other_exact_ranges=ranges)
        original = dict(self.saved)
        self.assertTrue(plan.matches_source(original, 1, other_exact_ranges=reversed(ranges)))
        self.assertFalse(plan.matches_source(original, 2, other_exact_ranges=ranges))
        self.assertFalse(plan.matches_source(original, 1, other_exact_ranges=ranges[:1]))
        self.saved[self.array_key] = b'\xff' * 8
        self.assertFalse(plan.matches_source(self.saved, 1, other_exact_ranges=ranges))
        self.assertTrue(plan.matches_source(original, 1, other_exact_ranges=ranges))

    def test_plan_excludes_only_the_headers_and_bodies_it_verifies(self):
        plan = self.compile()
        for attribute, value in (('dynamic_keys', plan.dynamic_keys | {self.document_key}),
                                 ('protected_ranges', ())):
            with self.subTest(attribute=attribute), self.assertRaises(TypeError):
                replace(plan, **{attribute: value})
        without_fields = replace(plan, fields=())
        self.assertTrue(without_fields.matches_source(self.saved, 1))
        self.assertEqual(without_fields.dynamic_keys, frozenset())
        self.assertEqual(without_fields.request_count, 0)
        self.assertTrue(any(start <= self.buffer < end for start, end in without_fields.protected_ranges))

    def test_replaced_recipe_cannot_authorize_a_different_cold_body_or_owner(self):
        plan = self.compile()
        field = plan.fields[0]
        paragraph = field.paragraphs[0]
        wrong_text = replace(field, text='Q' + self.text[1:])
        wrong_body = replace(paragraph, body=b'Q\0' + self.body[2:])
        wrong_owner = replace(paragraph, header=(self.paragraph, 16, self.array + 8, self.paragraph, 16))
        wrong_pointer = replace(paragraph, baseline_buffer=self.current_buffer)
        variants = ((wrong_text,), (replace(wrong_text, paragraphs=(wrong_body,)),),
                    (replace(field, paragraphs=(wrong_owner,)),),
                    (replace(field, paragraphs=(wrong_pointer,)),), [field], plan.fields * 2)
        for fields in variants:
            with self.subTest(fields=fields):
                self.assertFalse(replace(plan, fields=fields).matches_source(self.saved, 1))

    def test_same_length_different_current_body_invalidates_prepared_content(self):
        plan = self.compile()
        header = struct.pack('<2Q', self.current_buffer, self.units)
        changed = b'Q\0' + self.body[2:]
        read, requests = self.reader(self.samples(header, changed))
        with self.assertRaisesRegex(ValueError, 'body_content_changed'):
            plan.verify(read)
        self.assertEqual(len(requests), 7)

    def test_pointer_moved_between_the_two_current_samples(self):
        plan = self.compile()
        header = struct.pack('<2Q', self.current_buffer, self.units)
        changed = struct.pack('<2Q', self.current_buffer + 0x100, self.units)
        read, requests = self.reader(self.samples(header, self.body, second_header=changed))
        with self.assertRaisesRegex(ValueError, 'header_changed_during_read'):
            plan.verify(read)
        self.assertEqual(len(requests), 5)

    def test_body_mutation_between_the_two_current_samples(self):
        plan = self.compile()
        header = struct.pack('<2Q', self.current_buffer, self.units)
        read, requests = self.reader(self.samples(header, self.body, second_body=b'Q\0' + self.body[2:]))
        with self.assertRaisesRegex(ValueError, 'body_changed_during_read'):
            plan.verify(read)
        self.assertEqual(len(requests), 6)

    def test_new_length_is_rejected_before_reading_an_unreviewed_span(self):
        plan = self.compile()
        read, requests = self.reader(self.samples(struct.pack('<2Q', self.current_buffer, self.units + 1), self.body))
        with self.assertRaisesRegex(ValueError, 'body_length_changed'):
            plan.verify(read)
        self.assertEqual(requests, [self.array_key, self.header])

    def test_current_relocation_cannot_alias_an_exact_dependency(self):
        plan = self.compile(other_exact_ranges=[(self.current_buffer + 2, self.current_buffer + 4)])
        read, requests = self.reader(self.samples(struct.pack('<2Q', self.current_buffer, self.units), self.body))
        with self.assertRaisesRegex(ValueError, 'current_buffer_alias'):
            plan.verify(read)
        self.assertEqual(requests, [self.array_key, self.header])

    def test_independently_consumed_same_key_remains_exact(self):
        for key in (self.array_key, self.header, self.body_key):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'cold_dynamic_proof_invalid'):
                self.compile(extra_exact=[key])

    def test_independently_consumed_overlapping_cold_ranges_fail_compilation(self):
        for delta, expected in ((self.array + 2, 'cold_array_alias'),
                                (self.paragraph + 8, 'cold_header_alias'),
                                (self.buffer + 2, 'cold_buffer_alias')):
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, expected):
                    self.compile(other_exact_ranges=[(delta, delta + 2)])

    def test_tampered_cold_owner_or_late_packet_is_rejected(self):
        self.saved[self.array_key] = struct.pack('<Q', self.paragraph + 8)
        with self.assertRaisesRegex(ValueError, 'cold_dynamic_proof_invalid'):
            self.compile()
        array_proof = next(row for row in self.observation['dependencies'] if row['address'] == hex(self.array))
        array_proof['sha256'] = hashlib.sha256(self.saved[self.array_key]).hexdigest()
        with self.assertRaisesRegex(ValueError, 'cold_paragraph_ownership_invalid'):
            self.compile()
        self.observation['native_packet_id'] = 2
        with self.assertRaisesRegex(ValueError, 'cold_text_proof_invalid'):
            self.compile()

    def test_checked_native_read_failure_is_propagated(self):
        plan = self.compile()

        def read(*key):
            if key == self.array_key:
                return self.saved[key]
            if key == self.header:
                return struct.pack('<2Q', self.current_buffer, self.units)
            raise OSError('owner_pointer_changed')

        with self.assertRaisesRegex(OSError, 'owner_pointer_changed'):
            plan.verify(read)


if __name__ == '__main__':
    unittest.main()
