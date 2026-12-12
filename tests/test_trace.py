import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from elite_access.trace import TraceStore, TraceBusyError, TraceError, TraceIntegrityError, replay


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_roundtrip_preserves_provenance_and_frozen_payload(self):
        payload = {"label": "바디", "nested": {"value": 1}}
        with TraceStore(self.root, "build-1", "run-1") as store:
            returned = store.append("fixture", "semantic_state", payload)
            payload["nested"]["value"] = 9
            self.assertEqual(returned["payload"]["nested"]["value"], 1)
            store.append("input", "key_requested", {"key": "Down"})
            self.assertEqual(store.query(source="fixture"), [returned])
            path = store.path
        result = replay(path)
        self.assertTrue(result.complete)
        self.assertEqual(result.delivery_mode, "replay")
        self.assertEqual([r["source"] for r in result], ["fixture", "input"])
        self.assertEqual(result.build_id, "build-1")

    def test_single_writer_and_reopen_after_close(self):
        with TraceStore(self.root, "build", "session") as first:
            first.append("system", "started", {})
            with self.assertRaises(TraceBusyError):
                TraceStore(self.root, "build", "session")
        with TraceStore(self.root, "build", "session") as second:
            self.assertEqual(second.append("system", "continued", {})["seq"], 2)

    def test_corrupt_tail_is_reported_without_repair(self):
        with TraceStore(self.root, "build", "session") as store:
            store.append("journal", "event", {"event": "Docked"})
            path = store.path
        with path.open("ab") as stream:
            stream.write(b'{"schema":1')
        before = path.read_bytes()
        recovered = replay(path)
        self.assertFalse(recovered.complete)
        self.assertEqual(len(recovered.records), 1)
        self.assertEqual(recovered.diagnostics[0]["code"], "incomplete_tail")
        with self.assertRaises(TraceIntegrityError):
            TraceStore(self.root, "build", "session")
        self.assertEqual(path.read_bytes(), before)

    def test_rebuilds_index_after_log_commit_without_index_commit(self):
        with TraceStore(self.root, "build", "session") as store:
            first = store.append("status", "status", {"Flags": 1})
            path, db_path = store.path, store.db_path
        lost_index_record = {**first, "seq": 2, "payload": {"Flags": 2}}
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(lost_index_record) + "\n")
        with closing(sqlite3.connect(db_path)) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM observations").fetchone()[0], 1)
        with TraceStore(self.root, "build", "session") as reopened:
            self.assertEqual(len(reopened.query()), 2)
            self.assertEqual(reopened.append("system", "recovered", {})["seq"], 3)

    def test_rejects_mixed_build_or_sequence(self):
        with TraceStore(self.root, "build", "session") as store:
            first = store.append("native", "identity", {})
            path = store.path
        with self.assertRaises(TraceIntegrityError):
            TraceStore(self.root, "another-build", "session")
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({**first, "seq": 3}) + "\n")
        self.assertFalse(replay(path).complete)

    def test_mutated_log_is_detected_by_query_and_append(self):
        with TraceStore(self.root, "build", "session") as store:
            store.append("native", "identity", {"value": "abc"})
            raw = store.path.read_bytes().replace(b'"abc"', b'"xyz"')
            store.path.write_bytes(raw)
            with self.assertRaises(TraceIntegrityError):
                store.query()
            with store.path.open("ab") as stream:
                stream.write(b"\n")
            with self.assertRaises(TraceIntegrityError):
                store.append("system", "no", {})

    def test_invalid_input_does_not_corrupt_session(self):
        with TraceStore(self.root, "build", "session") as store:
            with self.assertRaises(ValueError):
                store.append("unknown", "bad", {})
            with self.assertRaises(ValueError):
                store.append("status", "bad", {"x": float("nan")})
            with self.assertRaises(ValueError):
                store.append("status", "bad", {}, observed_at="2026-01-01T00:00:00")
            self.assertEqual(store.append("system", "valid", {})["seq"], 1)
        with self.assertRaises(ValueError):
            TraceStore(self.root, "build", "../escape")

    def test_threads_share_contiguous_sequence(self):
        with TraceStore(self.root, "build", "session", durable=False) as store:
            failures = []
            def produce(worker):
                try:
                    for i in range(20):
                        store.append("fixture", "worker", {"worker": worker, "i": i})
                except Exception as exc:
                    failures.append(exc)
            workers = [threading.Thread(target=produce, args=(i,)) for i in range(4)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
            self.assertEqual(failures, [])
            self.assertEqual(len(store.query(limit=100)), 80)
            path = store.path
        self.assertEqual([r["seq"] for r in replay(path)], list(range(1, 81)))

    def test_durable_false_uses_normal_sync_and_flush_preserves_records(self):
        with TraceStore(self.root, "build", "sync-full", durable=True) as full_store:
            sync_full = full_store._db.execute("PRAGMA synchronous").fetchone()[0]
            self.assertEqual(sync_full, 2)  # FULL
        with TraceStore(self.root, "build", "sync-normal", durable=False) as fast_store:
            sync_normal = fast_store._db.execute("PRAGMA synchronous").fetchone()[0]
            self.assertEqual(sync_normal, 1)  # NORMAL
            fast_store.append("system", "fast_event", {"ok": True})
            fast_store.flush()
            path = fast_store.path
        result = replay(path, strict=True)
        self.assertTrue(result.complete)
        self.assertEqual([r["kind"] for r in result], ["fast_event"])

    def test_close_releases_stream_and_lease_when_db_commit_raises_sqlite_error(self):
        store = TraceStore(self.root, "build", "sqlite-close-err", durable=False)
        store.append("system", "ok", {})

        class _FailingDb:
            def __init__(self, real_db):
                self._real = real_db
                self.closed = False

            def commit(self):
                raise sqlite3.OperationalError("simulated disk full during commit")

            def close(self):
                self.closed = True
                self._real.close()

        real_db = store._db
        failing_db = _FailingDb(real_db)
        store._db = failing_db
        store.close()
        self.assertTrue(failing_db.closed)
        self.assertTrue(store._stream.closed)
        # Writer lock must be released so a new TraceStore can immediately reopen the session.
        with TraceStore(self.root, "build", "sqlite-close-err", durable=False) as reopened:
            self.assertEqual(reopened.append("system", "after_reopen", {})["seq"], 2)


if __name__ == "__main__":
    unittest.main()
