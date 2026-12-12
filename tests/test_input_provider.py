from dataclasses import replace
import threading
import unittest
from unittest.mock import patch
from pathlib import Path

from elite_access import current_menu_provider as module
from elite_access.input_observation import InputEpochGate
import test_current_menu_provider as fixtures
from elite_access.speech_output import ProductSpeechQueue
from test_speech_output import FakeTransport


class InputProviderTests(unittest.TestCase):
    setUp = fixtures.CurrentMenuProviderTests.setUp
    finish = fixtures.CurrentMenuProviderTests.finish
    wait_for = fixtures.CurrentMenuProviderTests.wait_for
    send = fixtures.CurrentMenuProviderTests.send
    message = fixtures.CurrentMenuProviderTests.message
    accept = fixtures.CurrentMenuProviderTests.accept

    def start(self):
        self.gate = InputEpochGate(fixtures.CONTEXT, self.host.owner, clock_ns=self.clock)
        self.gate.bind(); self.gate.foreground(True, neutral=True)
        self.clock.advance(100)
        self.provider = module.CurrentMenuProvider(Path('.'), host_check=self.host,
            _reader_factory=lambda *a: self.reader, _pins_loader=lambda *a: self.pins)
        self.provider.bind_input_gate(self.gate)
        self.provider.start(fixtures.CONTEXT, owned_handle=self.host.owner, stop=self.stop_event)
        return self.provider

    def input(self):
        self.clock.advance(100)
        self.gate.event(65, True)
        self.clock.advance(100)
        self.gate.event(65, False)
        self.clock.advance(100)

    def return_to_game(self):
        self.gate.foreground(False)
        self.gate.foreground(True, neutral=True)
        self.clock.advance(100)

    def complete_message(self, message):
        self.provider.message_started(message)
        self.provider.message_finished(message, {'outcome': 'completed', 'status_code': 0}, True)

    def test_foreground_bounce_suppresses_only_fresh_exact_completed_duplicate(self):
        self.start()
        original = self.accept()
        self.complete_message(original)
        self.return_to_game()
        self.assertFalse(self.provider.message_is_current(original))
        self.assertEqual(self.provider.repeat_messages(), [])
        self.send()
        self.wait_for(lambda: self.provider.status()['current_focus_available'])
        self.assertEqual(self.provider.poll_messages(), [])
        repeated, = self.provider.repeat_messages()
        self.assertEqual(repeated.text, original.text)
        self.assertIsNot(repeated, original)
        self.assertTrue(self.provider.message_is_current(repeated))
        self.assertFalse(self.provider.message_is_current(original))

    def test_foreground_bounce_allows_changed_focus_and_return_to_completed_item(self):
        self.start()
        original = self.accept()
        self.complete_message(original)
        self.return_to_game()
        self.assertEqual(self.accept(fixtures.prepared(label='Social', control='B')).text, 'Social')
        self.return_to_game()
        self.assertEqual(self.accept().text, original.text)

    def test_keyboard_activity_remains_visible_after_a_foreground_only_latest_epoch(self):
        self.start()
        original = self.accept()
        self.complete_message(original)
        self.input()
        self.return_to_game()
        self.assertEqual(self.gate.status()['epoch_reason'], 'neutral_armed')
        current = self.accept()
        self.assertEqual(current.text, original.text)
        self.assertFalse(self.provider.message_is_current(original))

    def test_leading_mark_without_verified_completion_cannot_suppress_after_bounce(self):
        self.start()
        original = self.accept()
        self.provider.message_started(original)
        self.return_to_game()
        self.assertEqual(self.accept().text, original.text)

    def no_focus(self, *, started_ns=None):
        started = self.clock() if started_ns is None else started_ns
        self.provider._gap(self.provider.HOME_NO_NAMED_FOCUS, prepare_started_ns=started)

    def stable_no_focus(self):
        self.no_focus()
        self.assertEqual(self.provider.poll_messages(), [])
        self.clock.advance(self.provider.NO_FOCUS_NOTICE_DELAY_NS)
        self.no_focus()
        self.assertEqual(self.provider.poll_messages(verified_only=True), [])
        notice, = self.provider.poll_messages()
        self.assertEqual(notice.text, '현재 메뉴 항목을 확인할 수 없습니다.')
        self.assertTrue(self.provider.message_is_current(notice))
        return notice

    def test_confirmed_missing_focus_retires_previous_content_and_announces_once(self):
        self.start()
        old = self.accept()
        notice = self.stable_no_focus()
        self.assertFalse(self.provider.message_is_current(old))
        self.assertEqual(self.provider.repeat_messages(), [])
        self.assertFalse(self.provider.status()['current_focus_available'])
        self.assertEqual(self.provider.status()['reason'], 'home_no_named_focus')
        output, transport = self.make_output()
        output.enqueue([notice])
        call = transport.call()
        self.assertEqual(call.text, notice.text)
        self.wait_for(lambda: self.provider._no_focus_announced)
        call.finish()
        self.wait_for(lambda: output.status()['active_key'] is None)

        started = self.clock()
        self.input()
        self.no_focus(started_ns=started)
        self.assertEqual(self.provider.status()['reason'], 'observed_input_pending')
        self.no_focus()
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertFalse(self.provider.message_is_current(notice))

        fresh = self.accept(fixtures.prepared(label='Solo', control='B'))
        self.assertEqual(fresh.text, 'Solo')
        self.assertTrue(self.provider.message_is_current(fresh))
        self.assertIsNot(self.stable_no_focus(), notice)

    def test_missing_focus_notice_expires_and_is_withdrawn_on_foreground_loss(self):
        self.start()
        self.accept()
        notice = self.stable_no_focus()
        self.clock.advance(self.provider.NO_FOCUS_OBSERVATION_MAX_NS + 1)
        self.assertFalse(self.provider.message_is_current(notice))
        fresh = self.stable_no_focus()
        self.assertIsNot(fresh, notice)
        self.gate.foreground(False)
        self.assertFalse(self.provider.message_is_current(fresh))
        self.no_focus()
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertEqual(self.provider.status()['reason'], 'observed_input_pending')

    def test_cold_preflight_restarts_at_new_epoch_without_cancelling_packet_body(self):
        checked, resume, packet_completed = (threading.Event() for _ in range(3))
        self.addCleanup(resume.set)
        original = self.reader.prepare
        begins = []

        def prepare(context, control, *, host_check):
            if not checked.is_set():
                checked.set()
                if not resume.wait(1):
                    raise AssertionError('preflight was not released')
            control.check_before_packet()
            begins.append(self.gate.status()['epoch'])
            self.input()
            control.check()
            packet_completed.set()
            return original(context, control, host_check=host_check)

        self.reader.prepare = prepare
        self.start()
        self.assertTrue(checked.wait(1))
        self.input()
        current_epoch = self.gate.status()['epoch']
        resume.set()
        self.assertTrue(packet_completed.wait(1))
        self.assertEqual(begins, [current_epoch])
        self.assertEqual(self.reader.close_count, 0)
        records = self.provider.drain_records()
        self.assertEqual(sum(row['kind'] == 'current_menu_cold_preempted' for row in records), 1)
        self.assertFalse(any(row.get('error_type') == '_ColdInputSuperseded' for row in records))

    def test_input_wakes_wait_for_missing_menu_without_clearing_speech_signal(self):
        entered_wait, waiting_again = threading.Event(), threading.Event()
        original = self.reader.prepare
        self.reader.menu_root_absent = True
        prepares = []

        def prepare(context, control, *, host_check):
            prepares.append(control)
            return original(context, control, host_check=host_check)

        def wait_for_root(provider, epoch):
            event = entered_wait if len(prepares) == 1 else waiting_again
            event.set()
            provider._wait_for_input_epoch(epoch, 10)

        self.reader.prepare = prepare
        with patch.object(module.CurrentMenuProvider, '_wait_for_menu_root', wait_for_root):
            self.start()
            self.assertTrue(entered_wait.wait(1))
            self.input()
            self.assertTrue(waiting_again.wait(1))
            self.assertTrue(self.gate.changed.is_set())
            self.assertTrue(self.provider.stop().complete)

    def test_home_key_wakes_idle_fence_and_replaces_the_spoken_item(self):
        entered_wait = threading.Event()
        original = module.CurrentMenuProvider._wait_for_input_epoch

        def wait(provider, epoch, delay):
            if delay > .5:
                entered_wait.set()
                delay = 20
            original(provider, epoch, delay)

        with patch.object(module.CurrentMenuProvider, '_wait_for_input_epoch', wait):
            self.start()
            old = self.accept()
            self.assertTrue(entered_wait.wait(1))
            self.input()
            self.assertFalse(self.provider.message_is_current(old))
            fresh = self.accept(fixtures.prepared(label='Social', control='B'))
            self.assertEqual(fresh.text, 'Social')
            self.assertTrue(self.provider.message_is_current(fresh))
            self.assertTrue(self.provider.stop().complete)

    def test_game_mode_key_wakes_idle_reader_without_opening_another_reader(self):
        mode = replace(fixtures.prepared(label='Open Play'), scope='supported_help',
                       context_texts=(('description', 'Fly with other players.'),))
        self.reader.initial = mode
        entered_wait = threading.Event()
        original = module.CurrentMenuProvider._wait_for_input_epoch

        def wait(provider, epoch, delay):
            if delay > .05 and provider._prepared is not None:
                entered_wait.set()
                delay = 20
            original(provider, epoch, delay)

        with patch.object(module.CurrentMenuProvider, '_wait_for_input_epoch', wait):
            self.start()
            old_message = self.accept(mode)
            self.assertTrue(entered_wait.wait(1))
            self.input()
            current = replace(fixtures.prepared(label='Solo Play', control='B'), scope=mode.scope,
                              context_texts=(('description', 'Fly on your own.'),))
            new_message = self.accept(current)
            self.assertEqual(new_message.text, 'Solo Play')
            self.assertFalse(self.provider.message_is_current(old_message))
            self.assertEqual(self.reader.prepare_count, 1)
            self.assertTrue(self.provider.stop().complete)

    def test_other_menu_wakes_after_key_release_without_reusing_the_old_message(self):
        session = replace(fixtures.prepared('Join Group'), scope='supported_session_action')
        self.reader.initial = session
        idle_wait, held_wait = threading.Event(), threading.Event()
        original = module.CurrentMenuProvider._wait_for_input_epoch

        def wait(provider, epoch, delay):
            if delay > 0 and provider._prepared is not None:
                idle_wait.set()
                delay = 20
            elif self.gate.status()['keys_held']:
                held_wait.set()
            original(provider, epoch, delay)
            self.clock.advance(100)

        with patch.object(module.CurrentMenuProvider, '_wait_for_input_epoch', wait):
            self.start()
            old = self.accept(session)
            self.assertTrue(idle_wait.wait(1))
            self.gate.event(40, True)
            self.assertTrue(held_wait.wait(1))
            self.assertEqual(self.reader.verify_count, 1)
            self.assertFalse(self.provider.message_is_current(old))
            self.assertEqual(self.provider.poll_messages(), [])

            self.gate.event(40, False)
            next_focus = replace(fixtures.prepared('Leave Group', 'B'), scope=session.scope)
            fresh = self.accept(next_focus)
            self.assertEqual(fresh.text, 'Leave Group')
            self.assertTrue(self.provider.message_is_current(fresh))
            self.assertEqual(self.reader.prepare_count, 1)
            self.assertTrue(self.provider.stop().complete)

    def test_epoch_diagnostics_separate_pending_keyboard_and_foreground_revocations(self):
        self.start()
        self.send()
        self.wait_for(lambda: self.provider._pending is not None)
        self.gate.event(65, True)
        self.assertEqual(self.provider.poll_messages(), [])
        self.gate.foreground(False)
        self.assertEqual(self.provider.poll_messages(), [])
        epochs = [row for row in self.provider.drain_records() if row['kind'] == 'current_menu_input_epoch']
        self.assertEqual([row['epoch_reason'] for row in epochs[-2:]], ['keyboard_activity', 'foreground_lost'])
        self.assertEqual([row['foreground'] for row in epochs[-2:]], [True, False])
        self.assertEqual([row['foreground_changed'] for row in epochs[-2:]], [False, True])
        self.assertEqual([row['keys_held'] for row in epochs[-2:]], [True, False])
        self.assertEqual([row['ready'] for row in epochs[-2:]], [False, False])
        self.assertEqual([row['pending_revoked'] for row in epochs[-2:]], [True, False])
        self.assertLessEqual(epochs[-2]['cutoff_perf_counter_ns'], epochs[-1]['cutoff_perf_counter_ns'])
        self.assertEqual(set(epochs[-1]), {'kind', 'partial_text_output', 'full_menu_semantics_verified',
            'epoch', 'cutoff_ns', 'cutoff_perf_counter_ns', 'epoch_reason', 'foreground', 'foreground_changed',
            'ready', 'keys_held', 'pending_revoked'})

    def test_old_pending_and_active_invalidated_without_reader_retirement(self):
        self.start()
        old = self.accept()
        self.provider.message_started(old)
        self.input()
        self.assertFalse(self.provider.message_is_current(old))
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertEqual(self.provider.repeat_messages(), [])
        self.assertFalse(self.provider.status()['current_focus_available'])
        self.assertEqual(self.reader.prepare_count, 1)
        new = self.accept(fixtures.prepared(label='Solo', control='B'))
        self.assertEqual(new.text, 'Solo')
        self.assertTrue(self.provider.message_is_current(new))
        self.assertEqual(self.reader.prepare_count, 1)

    def test_input_during_validation_suppresses_preinput_certificate(self):
        self.start()
        step = self.send(hold=True)
        self.input()
        step.release.set()
        self.assertTrue(step.returned.wait(1))
        self.wait_for(lambda: self.provider._observations.current() is not None)
        self.assertEqual(self.provider.poll_messages(), [])
        # Internal initial-plain acceptance is kept for the existing handoff,
        # but is never returned to the semantic engine/output queue.
        self.assertEqual(self.provider.poll(), [])
        self.assertIsNotNone(self.reader.prepared)
        self.assertEqual(self.reader.prepare_count, 1)
        new = self.accept(fixtures.prepared(label='Private', control='B'))
        self.assertEqual(new.text, 'Private')

    def test_after_complete_before_publish_event_cannot_publish_old_label(self):
        self.start()
        step = self.send(after_complete=lambda reader: self.input())
        self.assertTrue(step.returned.wait(1))
        self.wait_for(lambda: self.provider._observations.current() is not None)
        self.assertEqual(self.provider.poll_messages(), [])
        self.clock.advance(100)
        self.assertEqual(self.accept().text, 'Continue')
        self.assertEqual(self.reader.prepare_count, 1)

    def test_same_tick_cutoff_rejected_and_new_tick_fence_allowed(self):
        self.start()
        self.assertTrue(self.reader.prepared_event.wait(1))
        self.gate.event(65, True); self.gate.event(65, False)
        step = self.send()
        self.assertTrue(step.returned.wait(1))
        self.wait_for(lambda: self.provider._observations.current() is not None)
        self.assertEqual(self.provider.poll_messages(), [])
        self.clock.advance(100)
        self.assertTrue(self.provider.message_is_current(self.accept()))

    def test_stop_or_lifecycle_failure_cannot_reissue_repeat(self):
        self.start()
        old = self.accept()
        self.gate.fail('fake_owner_lost')
        self.assertFalse(self.provider.message_is_current(old))
        self.assertEqual(self.provider.repeat_messages(), [])
        self.assertFalse(self.provider.status()['current_focus_available'])

    def test_input_between_stamp_and_final_delivery_refuses_message(self):
        self.start()
        step = self.send(hold=True)
        original = self.provider._make_message
        def race(*a, **kw):
            result = original(*a, **kw)
            self.input()
            return result
        self.provider._make_message = race
        step.release.set()
        self.assertTrue(step.returned.wait(1))
        self.wait_for(lambda: self.provider._observations.current() is not None)
        self.assertEqual(self.provider.poll_messages(), [])
        self.assertEqual(self.reader.prepare_count, 1)

    def test_new_epoch_same_label_can_reannounce_after_interrupted_output(self):
        self.start()
        old = self.accept()
        self.provider.message_started(old)
        self.input()
        new = self.accept()
        self.assertIsNot(new, old)
        self.assertTrue(self.provider.message_is_current(new))
        self.provider.message_finished(old, {'outcome': 'completed', 'status_code': 0}, True)
        self.assertTrue(self.provider.message_is_current(new))

    def make_output(self, *, auto_start=True):
        transport = FakeTransport(auto_start=auto_start)
        output = ProductSpeechQueue(transport, is_current=self.provider.message_is_current,
            on_message_started=self.provider.message_started,
            on_message_finished=self.provider.message_finished)
        def close():
            output.stop(0); transport.release_all(); output.stop(1)
            self.assertFalse(output.status()['worker_alive'])
            self.assertFalse(output.status()['cancel_alive'])
        self.addCleanup(close)
        return output, transport

    def test_input_during_active_speech_uses_existing_cancel_queue(self):
        self.start()
        old = self.accept()
        output, transport = self.make_output()
        output.enqueue([old])
        call = transport.call()
        self.wait_for(lambda: output.status()['start_mark_received'])
        self.input()
        self.assertFalse(self.provider.message_is_current(old))
        output.refresh()
        self.assertTrue(transport.cancel_entered.wait(1))
        self.assertTrue(call.returned.wait(1))
        self.wait_for(lambda: output.status()['active_key'] is None)
        fresh = self.accept(fixtures.prepared(label='Solo', control='B'))
        output.enqueue([fresh])
        new = transport.call(1)
        self.assertEqual(new.text, 'Solo')
        new.finish()

    def test_input_before_leading_mark_preserves_orphan_cancel_deferral(self):
        self.start()
        old = self.accept()
        output, transport = self.make_output(auto_start=False)
        output.enqueue([old])
        call = transport.call()
        self.input()
        output.refresh()
        self.assertFalse(transport.cancellations)
        call.start()
        self.assertTrue(transport.cancel_entered.wait(1))
        self.assertTrue(call.returned.wait(1))
