"""Independent fake-pipe boundary checks; no native process is started."""
import unittest

from elite_access.native_client import NativeReadError
from native import test_fast_packet_log as fixture


class BoundaryTests(unittest.TestCase):
    setUp = fixture.FastRawPacketLogTests.setUp
    send = fixture.FastRawPacketLogTests.send
    assert_all_written = fixture.FastRawPacketLogTests.assert_all_written

    def test_eof_flushes_pending_and_poisons_connection(self):
        with self.assertRaisesRegex(NativeReadError, 'collector_connection_closed'):
            with self.session._buffer_pending_raw_log():
                self.send('native_pending_sample', opaque='x')
                self.session._next()
                self.session.messages.put(None)
                self.session._next()
        self.assertTrue(self.session.connection_failed)
        self.assertIsNone(self.session._buffered_raw_chars)
        self.assert_all_written()

    def test_error_observer_sees_prior_pending_bytes(self):
        seen = []

        def observer(row):
            if row['kind'] == 'native_error':
                self.assert_all_written()
                seen.append(row['kind'])

        self.session.observer = observer
        with self.session._buffer_pending_raw_log():
            self.send('native_pending_module_sample')
            self.session._next()
            self.send('native_error')
            self.session._next()
        self.assertEqual(seen, ['native_error'])

    def test_nested_or_open_packet_scope_is_rejected(self):
        with self.session._buffer_pending_raw_log():
            with self.assertRaisesRegex(NativeReadError, 'unavailable'):
                with self.session._buffer_pending_raw_log():
                    pass
        self.session.packet_id = 1
        with self.assertRaisesRegex(NativeReadError, 'unavailable'):
            with self.session._buffer_pending_raw_log():
                pass
