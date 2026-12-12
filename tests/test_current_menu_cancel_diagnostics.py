"""Check diagnostic records across an authentic provider and an in-process speech queue."""
from dataclasses import replace
import unittest

from elite_access import speech_output
import test_current_menu_provider as provider_fixture
from test_speech_output import FakeTransport, message


class CancelDiagnosticTests(unittest.TestCase):
    setUp=provider_fixture.CurrentMenuProviderTests.setUp
    start=provider_fixture.CurrentMenuProviderTests.start
    send=provider_fixture.CurrentMenuProviderTests.send
    accept=provider_fixture.CurrentMenuProviderTests.accept
    message=provider_fixture.CurrentMenuProviderTests.message
    wait_for=provider_fixture.CurrentMenuProviderTests.wait_for
    finish=provider_fixture.CurrentMenuProviderTests.finish

    def queue(self, *, auto_start=True, **callbacks):
        transport=FakeTransport(auto_start=auto_start)
        output=speech_output.ProductSpeechQueue(transport,**callbacks)
        self.addCleanup(output.stop,1)
        self.addCleanup(transport.release_all)
        return output,transport

    def active(self):
        self.start()
        msg=self.accept()
        output,transport=self.queue(is_current=self.provider.message_is_current,
            on_message_started=self.provider.message_started,on_message_finished=self.provider.message_finished)
        self.assertEqual(output.enqueue([msg])['accepted'],1)
        call=transport.call()
        self.wait_for(lambda:output.status()['start_mark_received'])
        return msg,output,transport,call

    def test_exact_age_boundary_latest_fence_and_first_cancel_record(self):
        msg,output,transport,call=self.active()
        first=self.provider._observations.current().certificate
        same=self.send()
        self.assertTrue(same.returned.wait(1))
        current=self.wait_for(lambda:(result:=self.provider._observations.current())
            and result.certificate.observation_seq>first.observation_seq and result)
        cert=current.certificate
        self.assertGreater(cert.completed_ns,first.completed_ns)
        self.clock.advance(cert.completed_ns+self.provider.MAX_CURRENT_AGE_NS-self.clock())
        self.assertTrue(self.provider.message_is_current(msg))
        self.assertFalse(output.refresh()['cancel_requested'])
        self.assertFalse(any(x['kind']=='current_menu_speech_age_rejected' for x in self.provider.drain_records()))
        self.clock.advance(1)
        self.assertFalse(self.provider.message_is_current(replace(msg)))
        self.assertFalse(self.provider.message_is_current(msg))
        self.assertFalse(self.provider.message_is_current(msg))
        self.assertTrue(output.refresh()['cancel_requested'])
        self.assertTrue(call.returned.wait(1))
        self.wait_for(lambda:output.status()['active_key'] is None)
        age,=[row for row in self.provider.drain_records() if row['kind']=='current_menu_speech_age_rejected']
        self.assertEqual(age['key'],msg.key)
        self.assertEqual(age['lease_issued_at'],msg.lease.issued_at)
        self.assertEqual(age['observation_seq'],cert.observation_seq)
        self.assertEqual(age['certificate_completed_ns'],cert.completed_ns)
        self.assertEqual(age['checked_monotonic_ns']-age['certificate_completed_ns'],age['age_ns'])
        self.assertEqual((age['age_limit_ns'],age['age_ns']),(1_500_000_000,1_500_000_001))
        self.assertIs(age['authority'],False)
        rows=output.drain_results()
        request,=[row for row in rows if row['kind']=='speech_cancel_requested']
        returned,=[row for row in rows if row['kind']=='speech_cancel_returned']
        self.assertEqual((request['token'],request['key'],request['lease_issued_at']),
                         (call.token,msg.key,msg.lease.issued_at))
        self.assertEqual(request['reason'],'expired_native')
        self.assertTrue(request['start_mark_received'])
        self.assertLessEqual(request['event_observed_monotonic_ns'],returned['event_observed_monotonic_ns'])
        self.assertEqual(transport.cancellations,[call.token])

    def test_observation_gap_cancels_without_claiming_age(self):
        msg,output,transport,call=self.active()
        self.provider._gap('synthetic_dependency_gap')
        output.refresh()
        self.assertTrue(call.returned.wait(1))
        self.wait_for(lambda:output.status()['active_key'] is None)
        self.assertFalse(any(row['kind']=='current_menu_speech_age_rejected' for row in self.provider.drain_records()))
        request,=[row for row in output.drain_results() if row['kind']=='speech_cancel_requested']
        self.assertEqual((request['reason'],request['token']),('expired_native',call.token))

    def test_first_request_before_start_still_waits_and_keeps_original_reason(self):
        gate=[True]
        output,transport=self.queue(auto_start=False,is_current=lambda _:gate[0])
        native=message('current')
        item=replace(native,lease=replace(native.lease,scope='current_menu'))
        self.assertEqual(output.enqueue([item])['accepted'],1)
        call=transport.call()
        gate[0]=False
        output.refresh()
        output.refresh()
        self.assertEqual(transport.cancellations,[])
        request,=[row for row in output.drain_results() if row['kind']=='speech_cancel_requested']
        self.assertEqual((request['reason'],request['start_mark_received'],request['token']),
                         ('expired_native',False,call.token))
        call.start()
        self.assertTrue(call.returned.wait(1))
        self.wait_for(lambda:output.status()['active_key'] is None)
        self.assertEqual(transport.cancellations,[call.token])
        self.assertFalse(any(row['kind']=='speech_cancel_requested' for row in output.drain_results()))
