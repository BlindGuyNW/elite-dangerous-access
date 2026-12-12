import unittest
from unittest.mock import Mock

from elite_access.runner_feedback import RunnerFeedback


class RunnerFeedbackTests(unittest.TestCase):
    def test_heartbeat_is_silent_but_new_phase_is_announced(self):
        transport = Mock()
        feedback = RunnerFeedback(transport)
        self.assertIsNone(feedback.publish({'phase': 'preflight'}))
        self.assertIsNotNone(feedback.publish({'phase': 'observing'}))
        self.assertIsNone(feedback.publish({'phase': 'observing', 'events': 900}))
        self.assertIsNotNone(feedback.publish({'phase': 'stopping'}))
        self.assertEqual(transport.speak.call_count, 2)
        self.assertEqual(transport.braille.call_count, 2)

    def test_failure_speech_has_cause_without_raw_path_or_error_content(self):
        from elite_access.i18n import use_language
        with use_language('ko'):
            feedback = RunnerFeedback(None)
            result = feedback.publish({'phase': 'failed', 'last_error':
                                       '[WinError 5] secret-private-path/active.json: injected words'})
            self.assertEqual(result['reason'], 'state_file')
            self.assertNotIn('secret', result['text'])
            self.assertNotIn('injected', result['text'])
            self.assertIn('기록 파일', result['text'])
            self.assertFalse(result['product_semantics'])
            self.assertIsNone(result['user_heard'])
        with use_language('en'):
            feedback_en = RunnerFeedback(None)
            result_en = feedback_en.publish({'phase': 'failed', 'last_error':
                                             '[WinError 5] secret-private-path/active.json: injected words'})
            self.assertEqual(result_en['reason'], 'state_file')
            self.assertNotIn('secret', result_en['text'])
            self.assertIn('record file', result_en['text'].lower())

    def test_speech_and_record_failures_do_not_block_braille_or_caller(self):
        transport = Mock()
        transport.speak.side_effect = RuntimeError('transport failure')
        transport.braille.return_value = 0
        recorder = Mock(side_effect=OSError('disk failure'))
        result = RunnerFeedback(transport, recorder).publish({'phase': 'failed'})
        self.assertEqual(result['speech_error_type'], 'RuntimeError')
        self.assertEqual(result['braille_result'], 0)
        self.assertEqual(result['record_error_type'], 'OSError')

    def test_unknown_error_is_not_interpreted_as_login_request(self):
        result = RunnerFeedback(None).publish({'phase': 'failed', 'last_error': 'unrecognized'})
        self.assertEqual(result['reason'], 'unclassified')
        self.assertNotIn('로그인', result['text'])

    def test_repeated_cleanup_failure_is_not_reannounced(self):
        transport = Mock()
        feedback = RunnerFeedback(transport)
        state = {'phase': 'failed', 'last_error': 'key_release_failed'}
        feedback.publish(state)
        self.assertIsNone(feedback.publish(state))
        self.assertEqual(transport.speak.call_count, 1)


if __name__ == '__main__':
    unittest.main()
