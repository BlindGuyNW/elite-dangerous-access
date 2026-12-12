"""Owned observer stop races and bounded diagnostic contents."""
import threading
import unittest
from unittest.mock import Mock
from dataclasses import replace
from elite_access.windows_input_observer import WindowsInputObserver,OWNER_STOPPING,_OwnerStopping
from elite_access.product_provider import ProductContext
from input_fakes import FakeAPI,Clock,wait_for
import test_product_runtime as fixtures

class RuntimeOwnerTests(unittest.TestCase):
 setUp=fixtures.ProductWorkerTests.setUp
 attach_current_provider=fixtures.ProductWorkerTests.attach_current_provider
 def test_shutdown_before_owner_check_returns_stop_sentinel_not_owner_failure(self):
  self.attach_current_provider();self.worker.stop.set();self.assertIs(self.worker.input_owner_check(self.worker.context,self.handle),OWNER_STOPPING)
  self.assertIs(self.worker.input_owner_check(replace(self.worker.context),self.handle),False)
  self.worker.state['game']={**self.identity,'creation':999}
  self.assertIs(self.worker.input_owner_check(self.worker.context,self.handle),False)
 def test_exact_sample_during_host_stop_after_probe(self):
  self.attach_current_provider();w=self.worker
  def probe():
   w.stop.set()
   return {'status':'running','running':True,'handle_verified':True,'identity':self.identity}
  self.handle.probe.side_effect=probe
  observer=WindowsInputObserver(w.context,self.handle,owner_check=w.input_owner_check,stop=w.stop,
   _api_factory=FakeAPI,_clock_ns=Clock())
  observer._api=FakeAPI();observer._started.set()
  with self.assertRaises(_OwnerStopping):observer._sample()
  self.assertFalse(observer.gate.can_observe())
 def test_stop_after_running_probe_is_stop_only_if_original_proof_stays_valid(self):
  self.attach_current_provider();w=self.worker
  def probe():w.stop.set();return {'status':'running','running':True,'handle_verified':True,'identity':self.identity}
  self.handle.probe.side_effect=probe
  self.assertIs(w.input_owner_check(w.context,self.handle),OWNER_STOPPING)
  w.stop.clear();self.handle.matches.return_value=False
  self.assertIs(w.input_owner_check(w.context,self.handle),False)


class StopBoundaryTests(unittest.TestCase):
 setUp=fixtures.ProductWorkerTests.setUp
 attach_current_provider=fixtures.ProductWorkerTests.attach_current_provider
 def test_stop_preserves_context_and_owner_reference_guards(self):
  self.attach_current_provider(); w=self.worker; w.stop.set(); c=w.context; h=self.handle
  self.assertIs(w.input_owner_check(c,h),OWNER_STOPPING)
  self.assertIs(w.input_owner_check(replace(c),h),False)
  self.assertIs(w.input_owner_check(c,Mock()),False)
  w.state['game']={**self.identity,'creation':999}
  self.assertIs(w.input_owner_check(c,h),False)
  w.state['game']={**self.identity,'pid':True}
  self.assertIs(w.input_owner_check(c,h),False)
 def test_preexisting_stop_is_not_an_exit_or_live_handle_proof(self):
  self.attach_current_provider();w=self.worker;w.stop.set();self.handle.probe.reset_mock()
  self.handle.probe.return_value.update(status='exited',running=False,signaled=True,exit_code=0,handle_verified=True)
  self.assertIs(w.input_owner_check(w.context,self.handle),OWNER_STOPPING)
  self.handle.probe.assert_not_called()
 def test_stop_sentinel_before_hook_binding_is_start_failure(self):
  api=FakeAPI(); stop=threading.Event();context=ProductContext('a'*64,'fixture',1,11,123,'C:/fake/game.exe')
  o=WindowsInputObserver(context,object(),owner_check=lambda c,h:OWNER_STOPPING,stop=stop,_api_factory=lambda:api,_clock_ns=Clock())
  self.addCleanup(lambda:(api.remove_allowed.set(),o.stop(1)))
  self.assertEqual(o.start()['error'],'input_observer_RuntimeError')
  self.assertFalse(o.status()['owner_exit_verified']); self.assertFalse(o.status()['stop_race_observed'])

class WorkerTests(unittest.TestCase):
 def make(self,check):
  self.api=FakeAPI();self.owner=object();self.stop=threading.Event();self.clock=Clock();self.context=ProductContext('a'*64,'fixture',1,11,123,'C:/fake/game.exe')
  self.o=WindowsInputObserver(self.context,self.owner,owner_check=check,stop=self.stop,_api_factory=lambda:self.api,_clock_ns=self.clock)
  self.addCleanup(lambda:(self.api.remove_allowed.set(),self.o.stop(1)));self.o.start();self.assertTrue(self.o.gate.can_observe())
 def test_stop_race_revokes_and_removes_original_hook(self):
  flag={'value':True};self.make(lambda c,o:flag['value'])
  flag['value']=OWNER_STOPPING
  wait_for(lambda:self.o.status()['stop_race_observed'])
  proof=self.o.stop(1);self.assertTrue(proof.complete);self.assertIsNone(self.o.status()['error']);self.assertFalse(self.o.gate.can_observe())
  tids=[v[1] for v in self.api.calls if v[0] in ('install','unhook')];self.assertEqual(len(set(tids)),1)
 def test_invalid_owner_still_fails_with_stage_and_fixed_reason(self):
  flag={'value':True};self.make(lambda c,o:flag['value']);flag['value']=False
  wait_for(lambda:self.o.status()['error'] is not None);s=self.o.status()
  self.assertEqual(s['error'],'input_observer_RuntimeError');self.assertEqual(s['error_detail']['stage'],'sample_owner');self.assertEqual(s['error_detail']['reason'],'input_original_owner_changed');self.assertFalse(s['stop_race_observed'])
 def test_untrusted_error_message_never_recorded_but_numeric_winerror_is(self):
  self.make(lambda c,o:True);e=OSError(5,'PRIVATE-DO-NOT-RECORD');e.winerror=5;self.api.pump=Mock(side_effect=e)
  wait_for(lambda:self.o.status()['error'] is not None);s=self.o.status();self.assertEqual(s['error_detail']['stage'],'message_pump');self.assertEqual(s['error_detail']['winerror'],5);self.assertIsNone(s['error_detail']['reason']);self.assertNotIn('PRIVATE-DO-NOT-RECORD',repr(s))
 def test_prior_actual_error_is_not_cleared_on_later_stop(self):
  self.make(lambda c,o:True);self.o._fail('input_callback_failed',stage='callback_observation',error=RuntimeError('secret'));self.stop.set();self.o.stop(1)
  self.assertEqual(self.o.status()['error'],'input_callback_failed');self.assertIsNone(self.o.status()['error_detail']['reason'])

if __name__=='__main__':unittest.main(verbosity=2)
