"""Independent retained-owner boundaries ported from the reviewed candidate."""
import unittest

import test_running_owner_transition as fixtures
from elite_access.windows_input_observer import _OwnerCheckFailure


class RunningOwnerBoundaryTests(unittest.TestCase):
    setUp = fixtures.RunningOwnerTransitionTests.setUp
    verdict = fixtures.RunningOwnerTransitionTests.verdict

    def test_owner_replacement_during_successful_image_query_rejected(self):
        original = self.api.path

        def path_and_replace(*args):
            result = original(*args)
            self.worker.owned_handle = object()
            return result

        self.api.QueryFullProcessImageNameW.side_effect = path_and_replace
        self.assertIs(self.verdict(), _OwnerCheckFailure.CYCLE_CHANGED)

    def test_public_matches_remains_bool_on_path_failure(self):
        self.assertIs(self.owner.matches(self.identity), True)
        self.api.QueryFullProcessImageNameW.side_effect = OSError('private')
        self.assertIs(self.owner.matches(self.identity), False)
