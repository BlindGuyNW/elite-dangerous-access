from pathlib import Path
import tempfile
import unittest

from elite_access.protocol import Observation
from elite_access.visual_evidence import development_observation


class VisualEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.artifact = self.project / 'fixture.jpg'
        self.artifact.write_bytes(b'fixture bytes, not a game screenshot')
        self.command_id = 'a' * 32
        self.command = {'screen': 'training response', 'evidence': 'fixture assertion',
                        'stage': 'gameplay', 'response_to': self.command_id,
                        'session_id': 'run', 'artifact': str(self.artifact)}
        self.delivered = Observation('build', 'run', 5, '2026-11-03T00:00:00Z', 'input',
                                     'key_delivered', {'command_id': self.command_id}).to_dict()

    def test_direct_view_attestation_remains_non_product(self):
        result = development_observation(self.command, self.project, [self.delivered])
        self.assertFalse(result['product_source'])
        self.assertTrue(result['game_response_verified'])
        self.assertEqual(result['key_delivered_seq'], 5)
        self.assertEqual(result['interpretation'], 'coordinator_attested')
        self.assertEqual(result['artifact']['path'], 'fixture.jpg')

    def test_request_without_delivery_cannot_become_outcome(self):
        requested = {**self.delivered, 'kind': 'key_requested'}
        with self.assertRaises(ValueError):
            development_observation(self.command, self.project, [requested])

    def test_delivery_from_other_session_is_rejected(self):
        old = {**self.delivered, 'session_id': 'previous'}
        with self.assertRaises(ValueError):
            development_observation(self.command, self.project, [old])

    def test_gameplay_requires_independent_view_artifact(self):
        command = {key: value for key, value in self.command.items() if key != 'artifact'}
        with self.assertRaises(ValueError):
            development_observation(command, self.project, [self.delivered])

    def test_other_directory_artifact_is_rejected(self):
        with tempfile.TemporaryDirectory() as other:
            outside = Path(other) / 'outside.jpg'
            outside.write_bytes(b'fixture')
            with self.assertRaises(ValueError):
                development_observation({**self.command, 'artifact': str(outside)}, self.project, [self.delivered])

    def test_general_observation_does_not_claim_game_response(self):
        result = development_observation({'screen': 'MainMenu', 'evidence': 'direct observation'}, self.project, [])
        self.assertNotIn('game_response_verified', result)

    def test_menu_training_and_unstaged_input_reactions_preserve_stage(self):
        for stage in ('menu', 'training', None):
            with self.subTest(stage=stage):
                result = development_observation({**self.command, 'stage': stage}, self.project, [self.delivered])
                self.assertTrue(result['game_response_verified'])
                self.assertEqual(result.get('stage'), stage)
                self.assertFalse(result['product_source'])
                self.assertEqual(result['key_delivered_seq'], 5)

    def test_menu_response_keeps_delivery_and_artifact_requirements(self):
        for stage in ('menu', 'training', None):
            command = {**self.command, 'stage': stage}
            with self.subTest(stage=stage, missing='delivery'):
                with self.assertRaises(ValueError):
                    development_observation(command, self.project, [])
            with self.subTest(stage=stage, missing='image'):
                with self.assertRaises(ValueError):
                    development_observation({**command, 'artifact': None}, self.project, [self.delivered])
            with self.subTest(stage=stage, mismatch='session'):
                with self.assertRaises(ValueError):
                    development_observation(command, self.project, [{**self.delivered, 'session_id': 'old'}])

    def test_menu_response_rejects_invalid_input_identifier(self):
        with self.assertRaises(ValueError):
            development_observation({**self.command, 'stage': 'menu', 'response_to': 'not-an-input-id'},
                                    self.project, [self.delivered])


if __name__ == '__main__':
    unittest.main()
