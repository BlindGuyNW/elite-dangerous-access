"""Owned stored strings remain research, with real registry and end checks."""
import struct
import unittest
from unittest.mock import patch

from native import current_registered_root_metadata as helper
from native.test_registered_dialog_text import RegisteredDialogMemory


class StoredStringMemory(RegisteredDialogMemory):
    def __init__(self, value='Stored <b>credits</b>\n한글', *, storage=9, duplicate=False):
        super().__init__()
        fields = [('creditsString', storage, 0x1d0)]
        if duplicate:
            fields.append(('creditsString', storage, 0x1d8))
        traits = self.make_traits('FixtureStoredStringApp', fields)
        self.app = self.attach(self.root, traits)
        self.string_slot = int(self.app['as3'], 16) + 0x1d0
        self.string_node = self.string(value) if value is not None else 0
        self.pack(self.string_slot, '<Q', self.string_node)
        self.string_bytes = struct.unpack_from('<Q', self.data, self.string_node)[0] if self.string_node else 0
        self.string_reads = 0
        self.drift = None

    def read(self, address, size, slot, owner, span):
        if getattr(self, 'string_bytes', 0) and address == self.string_bytes:
            self.string_reads += 1
            if self.string_reads == 2 and self.drift == 'body':
                self.data[address] ^= 1
            if self.string_reads == 1 and self.drift == 'header':
                self.pack(self.string_node + 32, '<I', size + 1)
        return super().read(address, size, slot, owner, span)

    def collect(self, **options):
        return self.capture_registered(root_metadata=True, root_metadata_string_field='creditsString', **options)


class StoredStringTests(unittest.TestCase):
    def test_stored_string_owned_chunks_rechecked_without_display_or_methods_claim(self):
        value = '한글 <b>stored</b>\n' * 500
        m = StoredStringMemory(value)
        with patch.object(helper, 'read_current_object_methods', side_effect=AssertionError('no methods')):
            result, requests = m.collect()
        self.assertTrue(result['complete'], result.get('error'))
        metadata = result['root_metadata_research']
        string = metadata['stored_string']
        self.assertEqual(string['value'], value)
        self.assertEqual(string['byte_count'], len(value.encode()))
        self.assertEqual(string['owner_slot'], hex(m.string_slot))
        self.assertTrue(metadata['native_end_verified'])
        self.assertFalse(string['displayed_text_verified'])
        self.assertFalse(string['product_eligible'])
        self.assertIsNone(metadata['methods'])
        raw_reads = [r for r in requests if r['event'] == 'attempt' and r['kind'] == 'read'
                     and r['request'][2:] == [m.string_node, m.string_bytes, len(value.encode())]]
        self.assertTrue(raw_reads)
        self.assertTrue(all(r['request'][1] <= 4096 for r in raw_reads))
        self.assertEqual({r['phase'] for r in raw_reads}, {'current_registered_root_metadata', 'end_recheck'})

    def test_empty_and_null_are_distinct(self):
        for value, state in [('', 'stored_string_pending_native_end'), (None, 'stored_null')]:
            m = StoredStringMemory(value)
            result, _ = m.collect()
            self.assertTrue(result['complete'], result.get('error'))
            observed = result['root_metadata_research']['stored_string']
            self.assertEqual(observed['state'], state)
            self.assertEqual(observed['value'], value)

    def test_changed_bytes_header_owner_and_bad_end_never_publish(self):
        for cause in ('body', 'header', 'root_owner', 'end'):
            with self.subTest(cause=cause):
                m = StoredStringMemory()
                if cause in ('body', 'header'):
                    m.drift = cause
                elif cause == 'root_owner':
                    m.root_changes_at_finish = True
                else:
                    m.end_override['validated'] = False
                result, _ = m.collect()
                self.assertFalse(result['complete'])
                self.assertNotIn('root_metadata_research', result)
                self.assertNotIn('candidates', result)

    def test_size_pointer_storage_and_ambiguous_names_fail(self):
        for cause in ('size', 'pointer', 'alignment', 'storage', 'duplicate', 'utf8'):
            with self.subTest(cause=cause):
                m = StoredStringMemory(storage=3 if cause == 'storage' else 9, duplicate=cause == 'duplicate')
                if cause == 'size':
                    m.pack(m.string_node + 32, '<I', 131073)
                elif cause == 'pointer':
                    m.pack(m.string_node, '<Q', 0)
                elif cause == 'alignment':
                    m.pack(m.string_slot, '<Q', m.string_node + 1)
                elif cause == 'utf8':
                    m.data[m.string_bytes] = 255
                result, _ = m.collect()
                self.assertFalse(result['complete'])
                self.assertNotIn('root_metadata_research', result)

    def test_options_fail_before_opening_and_default_does_not_read_string(self):
        for options in ({'root_metadata_string_field': 'creditsString'},
                        {'root_metadata': True, 'root_metadata_string_field': ''},
                        {'root_metadata': True, 'root_metadata_string_field': True},
                        {'root_metadata': True, 'root_metadata_string_field': 'x\0y'},
                        {'root_metadata': True, 'root_metadata_string_field': 'x' * 257},
                        {'root_metadata': True, 'root_metadata_string_field': 'creditsString',
                         'root_metadata_path': ['text'], 'root_metadata_text': True}):
            m = StoredStringMemory()
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, 'options_invalid'):
                m.capture_registered(**options)
            self.assertIsNone(m.packet_id)
        m = StoredStringMemory()
        with patch.object(helper, 'read_current_object_methods', return_value={}):
            result, _ = m.capture_registered(root_metadata=True)
        self.assertTrue(result['complete'])
        self.assertNotIn('stored_string', result['root_metadata_research'])
        self.assertEqual(m.string_reads, 0)


if __name__ == '__main__':
    unittest.main()
