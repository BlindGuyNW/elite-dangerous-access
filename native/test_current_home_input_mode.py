import unittest
from unittest.mock import patch

from native.test_current_receiver_generation_fence import fixture


class HomeInputModeFenceTests(unittest.TestCase):
    def test_input_mode_omissions_are_reported_as_partial_structural_equality(self):
        session, peer, plan = fixture(opted=False)
        plan._home_input_mode_omissions = 5

        result = plan.check(session)

        self.assertTrue(result['complete'], result)
        self.assertFalse(result['all_original_dependency_bytes_equal'])
        self.assertFalse(result['all_structural_dependency_bytes_equal'])
        self.assertEqual(result['home_input_mode_diagnostic_omissions'], 5)
        self.assertEqual(result['packet_end']['commands'], result['request_count'])
        self.assertEqual(peer.ends, 1)

    def test_input_mode_omissions_require_the_native_end_with_owner_verification(self):
        session, peer, plan = fixture(opted=False)
        plan._home_input_mode_omissions = 5
        original_end = session.end

        def missing_owner_verification():
            return {**original_end(), 'identity_and_file_verified_at_end': False}

        with patch.object(session, 'end', side_effect=missing_owner_verification):
            result = plan.check(session)

        self.assertFalse(result['complete'])
        self.assertTrue(result['plan_retired'])
        self.assertEqual(result['error']['message'], 'current_read_fence_home_input_mode_native_end_unverified')
        self.assertEqual(peer.ends, 1)
