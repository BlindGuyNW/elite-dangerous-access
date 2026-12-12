from dataclasses import replace
import unittest
from unittest.mock import Mock

from elite_access.windows_input_observer import ObserverStopProof
from elite_access.product_provider import ProductContext
import test_product_runtime as fixtures


class InputRuntimeTests(unittest.TestCase):
    setUp = fixtures.ProductWorkerTests.setUp
    attach_current_provider = fixtures.ProductWorkerTests.attach_current_provider
    current_message = fixtures.ProductWorkerTests.current_message
    attach_mock_speech = fixtures.ProductWorkerTests.attach_mock_speech

    def test_original_context_handle_identity_required(self):
        self.attach_current_provider()
        context = self.worker.context
        self.assertTrue(self.worker.input_owner_check(context, self.handle))
        self.assertFalse(self.worker.input_owner_check(replace(context), self.handle))
        self.assertFalse(self.worker.input_owner_check(context, Mock()))
        self.handle.probe.return_value['identity'] = {**self.identity, 'creation': 999}
        self.assertFalse(self.worker.input_owner_check(context, self.handle))
        self.handle.probe.return_value['identity'] = {**self.identity, 'pid': float(self.identity['pid'])}
        self.assertFalse(self.worker.input_owner_check(context, self.handle))

    def test_unbound_observer_rejects_even_provider_allowed_message(self):
        provider = self.attach_current_provider()
        message = self.current_message()
        provider.allowed.append(message)
        self.assertTrue(self.worker.message_is_current(message))
        self.worker.input_observer.gate.fail('fake_observer_lost')
        self.assertFalse(self.worker.message_is_current(message))
        self.assertTrue(self.handle.probe.return_value['running'])

    def test_stop_incomplete_retains_observer_context_and_original_handle(self):
        self.attach_current_provider()
        observer, context = self.worker.input_observer, self.worker.context
        observer.proof = ObserverStopProof(False, True, False, 'fake_unhook_error')
        self.assertFalse(self.worker.pause())
        self.assertEqual(self.worker.state['cleanup_state'], 'failed')
        self.assertIs(self.worker.input_observer, observer)
        self.assertIs(self.worker.context, context)
        self.assertIs(self.worker.owned_handle, self.handle)
        self.handle.close.assert_not_called()
        self.assertFalse(observer.gate.can_observe())
        observer.proof = ObserverStopProof(True, True, True)
        self.assertTrue(self.worker.pause())
        self.assertIsNone(self.worker.input_observer)
        self.handle.close.assert_not_called()

    def test_fresh_observer_object_per_resumed_cycle(self):
        provider = self.attach_current_provider()
        first = self.worker.input_observer
        self.assertTrue(self.worker.pause())
        self.worker.provider_factory = lambda: type(provider)(self.root,
            host_check=self.worker.acquisition_host_check)
        self.assertTrue(self.worker.start_cycle())
        self.assertIsNot(self.worker.input_observer, first)
        self.assertIsNot(self.worker.input_observer.context, first.context)
        self.assertFalse(first.gate.can_observe())

    def test_observer_failure_queues_cancel_before_failure_pause(self):
        self.attach_current_provider()
        speech = self.attach_mock_speech()
        self.worker.input_observer.gate.fail('fake_observer_failure')
        with self.assertRaisesRegex(RuntimeError, 'product_input_observer_failed'):
            self.worker.poll()
        speech.refresh.assert_called_once()
        self.assertTrue(self.worker.pause())
        self.handle.close.assert_not_called()

    def test_original_exit_precedes_derivative_observer_owner_error(self):
        self.attach_current_provider()
        self.worker.input_observer.gate.fail('input_original_owner_changed')
        self.handle.probe.return_value.update(status='exited', running=False, signaled=True, exit_code=0)
        self.worker.poll()
        self.assertEqual(self.worker.state['stop_reason'], 'game_exited')
        self.assertEqual(self.worker.state['cleanup_state'], 'complete')
        self.assertIsNone(self.worker.state['last_error'])
        self.assertIsNone(self.worker.input_observer)
        self.handle.close.assert_not_called()

    def test_unknown_or_mismatched_original_handle_is_not_normal_exit(self):
        self.attach_current_provider()
        self.worker.input_observer.gate.fail('input_original_owner_changed')
        self.handle.probe.return_value.update(status='unknown', running=None, signaled=None, exit_code=None)
        with self.assertRaises(RuntimeError):
            self.worker.poll()
        self.assertNotEqual(self.worker.state.get('stop_reason'), 'game_exited')
        self.handle.probe.return_value.update(status='exited', signaled=True, exit_code=0,
            identity={**self.identity, 'creation': 999})
        with self.assertRaises(RuntimeError):
            self.worker.poll()
        self.assertNotEqual(self.worker.state.get('stop_reason'), 'game_exited')
