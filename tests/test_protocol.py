import math
import unittest

from elite_access.protocol import Observation, ProtocolError, SemanticState, parse_timestamp


class ProtocolTests(unittest.TestCase):
    def observation(self, **changes):
        data = dict(schema=1, build_id="build", session_id="run", seq=1,
                    observed_at="2026-11-03T10:00:00Z", source="status", kind="Status", payload={})
        data.update(changes)
        return Observation.from_dict(data)

    def test_round_trip_and_payload_copy(self):
        payload = {"Flags": 1 << 40, "nested": [1, 2]}
        obs = self.observation(payload=payload)
        payload["nested"].append(3)
        exported = obs.to_dict()
        exported["payload"]["nested"].append(4)
        self.assertEqual(obs.payload["nested"], [1, 2])
        self.assertEqual(Observation.from_dict(obs.to_dict()), obs)

    def test_invalid_envelopes_are_rejected(self):
        for changes in ({"seq": True}, {"seq": 0}, {"schema": True}, {"source": []},
                        {"source": "guessed"}, {"session_id": ""}, {"payload": {"n": math.nan}},
                        {"payload": {1: "key"}}, {"observed_at": "2026-11-03T10:00:00"}):
            with self.subTest(changes=changes), self.assertRaises(ProtocolError):
                self.observation(**changes)

    def test_unknown_envelope_field_cannot_smuggle_trust(self):
        data = self.observation().to_dict()
        data["verified"] = True
        with self.assertRaises(ProtocolError):
            Observation.from_dict(data)

    def test_timestamp_requires_explicit_utc(self):
        self.assertEqual(parse_timestamp("2026-11-03T10:00:00+00:00").hour, 10)
        for timestamp in (None, "yesterday", "2026-11-03T19:00:00+09:00"):
            with self.assertRaises(ProtocolError):
                parse_timestamp(timestamp)

    def test_unknown_semantics_remain_null(self):
        state = SemanticState()
        self.assertTrue(all(value is None for value in state.to_dict().values()))

    def test_semantic_domains_are_not_coerced(self):
        for changes in ({"focused": 1}, {"position": 0}, {"position": 2, "count": 1},
                        {"generation": True}, {"value": math.inf}, {"label": "bad\0label"}):
            with self.subTest(changes=changes), self.assertRaises(ProtocolError):
                SemanticState(**changes)


if __name__ == "__main__":
    unittest.main()
