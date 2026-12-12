import unittest
from elite_access.windows_input_observer import OWNER_EXITED, OWNER_STOPPING, WindowsInputObserver
from input_fakes import Clock, FakeAPI, wait_for
from elite_access.product_provider import ProductContext
import threading
from unittest.mock import Mock
from dataclasses import replace
import test_product_runtime as fixtures

class ObserverExit(unittest.TestCase):
 def make(self):
  self.api=FakeAPI();self.owner=object();self.clock=Clock();self.status=True
  self.context=ProductContext('a'*64,'fixture',1,11,123,'C:/fake/game.exe')
  self.observer=WindowsInputObserver(self.context,self.owner,owner_check=lambda c,o:self.status,stop=threading.Event(),_api_factory=lambda:self.api,_clock_ns=self.clock)
  self.addCleanup(lambda:(self.api.remove_allowed.set(),self.observer.stop(1)))
  self.observer.start();self.assertTrue(self.observer.gate.can_observe())
 def test_verified_exit_revokes_and_drains_without_error(self):
  self.make();self.status=OWNER_EXITED;wait_for(lambda:self.observer.status()['owner_exit_verified']);self.assertTrue(self.observer.status()['owner_exit_verified']);proof=self.observer.stop(1);self.assertTrue(proof.complete);self.assertIsNone(self.observer.status()['error']);self.assertFalse(self.observer.gate.can_observe())
 def test_unverified_owner_still_fails(self):
  self.make();self.status=False;wait_for(lambda:self.observer.status()['error'] is not None);self.assertIsNotNone(self.observer.status()['error']);self.assertEqual(self.observer.status()['error'],'input_observer_RuntimeError');self.assertFalse(self.observer.status()['owner_exit_verified'])
 def test_owner_exit_before_initial_binding_remains_start_failure(self):
  self.api=FakeAPI();self.owner=object();self.clock=Clock()
  self.context=ProductContext('a'*64,'fixture',1,11,123,'C:/fake/game.exe')
  self.observer=WindowsInputObserver(self.context,self.owner,owner_check=lambda c,o:OWNER_EXITED,stop=threading.Event(),_api_factory=lambda:self.api,_clock_ns=self.clock)
  self.addCleanup(lambda:(self.api.remove_allowed.set(),self.observer.stop(1)))
  self.assertEqual(self.observer.start()['error'],'input_observer_RuntimeError');self.assertFalse(self.observer.status()['owner_exit_verified'])
 def test_other_runtime_error_after_exit_signal_remains_failure(self):
  self.make();self.api.pump=Mock(side_effect=RuntimeError('test failure'));wait_for(lambda:self.observer.status()['error'] is not None);self.assertIsNotNone(self.observer.status()['error']);self.assertEqual(self.observer.status()['error'],'input_observer_RuntimeError');self.assertFalse(self.observer.status()['owner_exit_verified'])

class ProofTests(unittest.TestCase):
 setUp=fixtures.ProductWorkerTests.setUp
 attach_current_provider=fixtures.ProductWorkerTests.attach_current_provider
 def test_only_exact_original_signaled_exit_with_int_code(self):
  self.attach_current_provider(); w=self.worker; c=w.context; h=self.handle
  h.probe.return_value.update(status='exited',running=False,signaled=True,exit_code=0,handle_verified=True)
  self.assertIs(w.input_owner_check(c,h),OWNER_EXITED)
  for key,val in [('signaled',False),('handle_verified',False),('exit_code',False),('running',None),('identity',{**self.identity,'creation':999})]:
   before=h.probe.return_value[key];h.probe.return_value[key]=val
   with self.subTest(key=key):self.assertIs(w.input_owner_check(c,h),False)
   h.probe.return_value[key]=before
  self.assertIs(w.input_owner_check(replace(c),h),False);self.assertIs(w.input_owner_check(c,Mock()),False)
  h.matches.return_value=False;self.assertIs(w.input_owner_check(c,h),False)
  h.matches.return_value=True
  w.stop.set();self.assertIs(w.input_owner_check(c,h),OWNER_STOPPING)

if __name__=='__main__': unittest.main(verbosity=2)
