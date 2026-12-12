from pathlib import Path
import unittest
from unittest.mock import patch
from native.fixtures.current_selected_projection_test_fixture import literal_fixture
from native.current_literal_projection import refresh_literal_selected_projection
from native.current_focus_projection_fresh import ProjectionFreshUnsupported,_ProjectionAttempt

class Tests(unittest.TestCase):
 def setUp(self):
  self.s,self.c,self.cap,self.peer,self.p=literal_fixture();self.calls=[]
  timer=patch('time.monotonic',side_effect=lambda:self.s.now);timer.start();self.addCleanup(timer.stop)
 def run_refresh(self,callback=None):
  def cb(*args):
   self.calls.append('entered')
   return callback(*args) if callback else None
  return refresh_literal_selected_projection(self.p,self.s,self.c,source_gate=lambda stage:True,
   host_gate=lambda stage:True,stop=lambda:False,on_prepared=cb,clock=lambda:self.s.now)
 def events(self,record):return [(x['stage'],x['outcome']) for x in record['projection_diagnostics']['events']]
 def test_success_records_all_steps_and_bounded(self):
  t=self.run_refresh();e=self.events(t.to_record())
  for stage in ('runtime_proof_seal','literal_proof_seal','endpoint','receipt_consume','build_prepared','on_prepared','final_seal'):
   self.assertIn((stage,'enter'),e);self.assertIn((stage,'return'),e)
  self.assertEqual(self.calls,['entered']);self.assertLessEqual(len(e),256)
  self.assertIsNotNone(t.take())
 def test_before_callback_failure(self):
  with patch('native.current_runtime_projection._seal_runtime_proof',side_effect=ValueError('before_callback')):
   with self.assertRaises(ProjectionFreshUnsupported) as err:self.run_refresh()
  e=self.events(err.exception.record);self.assertIn(('runtime_proof_seal','raise'),e);self.assertNotIn(('on_prepared','enter'),e);self.assertEqual(self.calls,[])
  self.assertTrue(self.p._retired)
 def test_literal_seal_failure_before_callback(self):
  with patch('native.current_literal_projection._seal_literal_proof',side_effect=ValueError('literal_seal_fault')):
   with self.assertRaises(ProjectionFreshUnsupported) as err:self.run_refresh()
  e=self.events(err.exception.record);self.assertIn(('runtime_proof_seal','return'),e);self.assertIn(('literal_proof_seal','raise'),e);self.assertNotIn(('on_prepared','enter'),e)
 def test_literal_integrity_failure_after_callback(self):
  def cb(*_):
   stop=patch('native.current_literal_projection._literal_integrity',side_effect=ValueError('literal_integrity_fault'))
   stop.start();self.addCleanup(stop.stop)
  with self.assertRaises(ProjectionFreshUnsupported) as err:self.run_refresh(cb)
  e=self.events(err.exception.record);self.assertIn(('on_prepared','return'),e);self.assertIn(('check_literal_integrity','raise'),e)
 def test_base_exception_is_rethrown_and_retired(self):
  def cb(*_):raise KeyboardInterrupt('fixture')
  with self.assertRaises(KeyboardInterrupt):self.run_refresh(cb)
  self.assertTrue(self.p._retired);self.assertTrue(self.cap._original._fence.retired)
 def test_callback_throws(self):
  def cb(*_):raise ValueError('callback_fault')
  with self.assertRaises(ProjectionFreshUnsupported) as err:self.run_refresh(cb)
  e=self.events(err.exception.record);self.assertIn(('on_prepared','enter'),e);self.assertIn(('on_prepared','raise'),e);self.assertNotIn(('on_prepared','return'),e);self.assertNotIn(('final_seal','enter'),e)
  self.assertTrue(self.p._retired)
 def test_after_callback_deadline(self):
  def cb(*_):self.s.now=1.0
  with self.assertRaises(ProjectionFreshUnsupported) as err:self.run_refresh(cb)
  e=self.events(err.exception.record);self.assertIn(('on_prepared','return'),e);self.assertIn(('check_critical_1_full_1','raise'),e);self.assertNotIn(('final_seal','enter'),e)
  self.assertTrue(self.p._retired)
 def test_final_seal_failure_preserves_callback_status(self):
  with patch.object(_ProjectionAttempt,'seal',side_effect=ValueError('seal_fault')):
   with self.assertRaises(ProjectionFreshUnsupported) as err:self.run_refresh()
  e=self.events(err.exception.record);self.assertIn(('on_prepared','return'),e);self.assertIn(('final_seal','raise'),e);self.assertTrue(self.p._retired)
 def test_bounded_diagnostics(self):
  t=self.run_refresh();a=t._attempt
  for _ in range(300):a._mark('fixture','enter')
  d=t.to_record()['projection_diagnostics'];self.assertEqual(len(d['events']),256);self.assertGreater(d['dropped'],0);self.assertIs(d['truncated'],True)
  self.assertFalse(a.failed)
class AppendFails(list):
 def append(self,item):raise MemoryError('fixture_append')
class CounterFails:
 def __add__(self,other):raise MemoryError('fixture_counter')
class DiagnosticFaultTests(unittest.TestCase):
 def attempt(self):
  a=object.__new__(_ProjectionAttempt);a._diagnostics={'schema':1,'events':[],'truncated':False,'dropped':0,'incomplete':False,'pre_endpoint_critical_checks':0,'pre_endpoint_critical_returns':0,'pre_endpoint_critical_failures':0};a._diagnostic_verbose=False;return a
 def test_timer_keyboard_interrupt_rethrown_before_body(self):
  a=self.attempt();calls=[]
  with patch('native.current_focus_projection_fresh.time.perf_counter',side_effect=KeyboardInterrupt('fixture')):
   with self.assertRaises(KeyboardInterrupt):
    with a._span('on_prepared'):calls.append(True)
  self.assertEqual(calls,[])
 def test_ordinary_timer_failure_preserves_body_marks_incomplete(self):
  a=self.attempt();calls=[]
  with patch('native.current_focus_projection_fresh.time.perf_counter',side_effect=OSError('fixture')):
   with a._span('on_prepared'):calls.append(True)
  self.assertEqual(calls,[True]);self.assertIs(a._diagnostics['incomplete'],True)
 def test_counter_failure_does_not_hide_guard_exception(self):
  a=self.attempt();a._diagnostics['pre_endpoint_critical_checks']=CounterFails()
  with patch.object(_ProjectionAttempt,'_check_impl',side_effect=ValueError('underlying_guard')) as check:
   with self.assertRaisesRegex(ValueError,'underlying_guard'):a.check(critical=True)
  self.assertTrue(check.called);self.assertIs(a._diagnostics['incomplete'],True)
 def test_invalid_counter_stays_serializable_in_complete_ticket(self):
  session,context,cap,peer,program=literal_fixture();original=_ProjectionAttempt.__init__
  def initialize(self,*args,**kw):
   original(self,*args,**kw);self._diagnostics['pre_endpoint_critical_checks']=CounterFails()
  with patch.object(_ProjectionAttempt,'__init__',initialize),patch('time.monotonic',side_effect=lambda:session.now):
   ticket=refresh_literal_selected_projection(program,session,context,source_gate=lambda stage:True,host_gate=lambda stage:True,stop=lambda:False,on_prepared=lambda *args:None,clock=lambda:session.now)
  record=ticket.to_record();self.assertTrue(record['complete']);self.assertTrue(record['projection_diagnostics']['incomplete']);self.assertIsNone(record['projection_diagnostics']['pre_endpoint_critical_checks']);self.assertIsNotNone(ticket.take())
 def test_nonfinite_timer_marks_incomplete(self):
  a=self.attempt()
  with patch('native.current_focus_projection_fresh.time.perf_counter',return_value=float('nan')):
   with a._span('fixture'):pass
  self.assertTrue(a._diagnostics['incomplete'])
 def test_lost_events_explicit_in_complete_ticket(self):
  session,context,cap,peer,program=literal_fixture();calls=[];original=_ProjectionAttempt.__init__
  def initialize(self,*args,**kw):
   original(self,*args,**kw);self._diagnostics['events']=AppendFails()
  with patch.object(_ProjectionAttempt,'__init__',initialize),patch('time.monotonic',side_effect=lambda:session.now):
   ticket=refresh_literal_selected_projection(program,session,context,source_gate=lambda stage:True,host_gate=lambda stage:True,stop=lambda:False,on_prepared=lambda *args:calls.append('entered'),clock=lambda:session.now)
  record=ticket.to_record();self.assertEqual(calls,['entered']);self.assertTrue(record['complete']);self.assertTrue(record['projection_diagnostics']['incomplete']);self.assertIsNotNone(ticket.take())
if __name__=='__main__':unittest.main(verbosity=2)
