from pathlib import Path
import tempfile
import unittest

from elite_access.coverage import CoverageStore
from elite_access.trace import TraceStore


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = CoverageStore(self.root / "coverage.json", "build-1")
        self.fixture = self.root / "synthetic-result.json"
        self.fixture.write_text('{"passed":true}', encoding="utf-8")
        with TraceStore(self.root / "traces", "build-1", "run-1") as trace:
            trace.append("status", "status", {"Flags": 1})
            self.trace_path = trace.path

    def family(self, store=None):
        return next(row for row in (store or self.store).report()["families"] if row["feature_id"] == "ship_status")

    def test_empty_inventory_is_unknown_and_read_only(self):
        report = self.store.report()
        self.assertEqual(report["accepted_count"], 0)
        self.assertFalse(report["whole_game_complete"])
        self.assertFalse(self.store.path.exists())

    def test_automated_pass_cannot_claim_runtime_or_acceptance(self):
        self.store.record("ship_status", source="fixture", evidence_type="automated", outcome="pass", evidence=self.fixture)
        row = self.family()
        self.assertEqual(row["automated"], "pass")
        self.assertEqual(row["runtime"], "unknown")
        self.assertFalse(row["accepted"])
        with self.assertRaises(ValueError):
            self.store.record("ship_status", source="fixture", evidence_type="runtime", outcome="pass", evidence=self.fixture, session_id="run-1")

    def test_runtime_observation_and_explicit_user_report_stay_separate(self):
        self.store.record("ship_status", source="status", evidence_type="runtime", outcome="pass", evidence=self.trace_path, session_id="run-1")
        self.assertFalse(self.family()["accepted"])
        with self.assertRaises(ValueError):
            self.store.record("ship_status", source="status", evidence_type="user_acceptance", outcome="pass", evidence=self.trace_path, session_id="run-1")
        self.store.record("ship_status", source="status", evidence_type="user_acceptance", outcome="pass", evidence=self.trace_path,
                          session_id="run-1", user_confirmed=True, note="Synthetic test of an explicit user report; no real user acceptance")
        self.assertTrue(self.family()["accepted"])
        self.assertFalse(self.store.report()["whole_game_complete"])

    def test_build_drift_and_source_claim_mismatch_are_rejected(self):
        other = CoverageStore(self.store.path, "build-2")
        with self.assertRaises(ValueError):
            other.record("ship_status", source="status", evidence_type="runtime", outcome="pass", evidence=self.trace_path, session_id="run-1")
        with self.assertRaises(ValueError):
            self.store.record("ship_status", source="native", evidence_type="runtime", outcome="pass", evidence=self.trace_path, session_id="run-1")
        self.store.record("ship_status", source="status", evidence_type="runtime", outcome="pass", evidence=self.trace_path, session_id="run-1")
        self.assertEqual(self.family(other)["runtime"], "unknown")

    def test_later_failure_invalidates_prior_acceptance(self):
        self.store.record("ship_status", source="status", evidence_type="runtime", outcome="pass", evidence=self.trace_path, session_id="run-1")
        self.store.record("ship_status", source="status", evidence_type="user_acceptance", outcome="pass", evidence=self.trace_path,
                          session_id="run-1", user_confirmed=True, note="Synthetic acceptance")
        self.store.record("ship_status", source="fixture", evidence_type="automated", outcome="fail", evidence=self.fixture, note="Regression")
        self.assertFalse(self.family()["accepted"])

    def test_duplicate_record_does_not_inflate_coverage(self):
        for _ in range(3):
            self.store.record("ship_status", source="fixture", evidence_type="automated", outcome="pass", evidence=self.fixture)
        self.assertEqual(self.family()["evidence_count"], 1)

    def test_missing_or_changed_evidence_becomes_stale(self):
        self.store.record("ship_status", source="status", evidence_type="runtime", outcome="pass", evidence=self.trace_path, session_id="run-1")
        with self.trace_path.open("ab") as stream:
            stream.write(b"\n")
        self.assertEqual(self.family()["runtime"], "stale")
        self.assertFalse(self.family()["accepted"])

    def test_incomplete_trace_cannot_certify_runtime(self):
        with self.trace_path.open("ab") as stream:
            stream.write(b'{"partial":')
        with self.assertRaises(Exception):
            self.store.record("ship_status", source="status", evidence_type="runtime", outcome="pass", evidence=self.trace_path, session_id="run-1")


if __name__ == "__main__":
    unittest.main()
