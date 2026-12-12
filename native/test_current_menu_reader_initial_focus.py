"""Initial unchanged fence then projection; invented sessions only."""
import copy,json,unittest
from types import SimpleNamespace
from unittest.mock import patch
from native import test_current_menu_reader_projection as fixture
from native.current_menu_reader import _InitialFocusCheck
from native.fixtures.current_focus_children_test_fixture import whole_fixture
from native.current_focus_children_refresh import refresh_focus_children

class InitialFocusTests(unittest.TestCase):
 setUp=fixture.Tests.setUp
 prepare=fixture.Tests.prepare
 validate=fixture.Tests.validate
 def test_initial_plain_then_fast_preserves_same_live_source(self):
  prepared=self.prepare();plan=self.r.plan;program=self.r._projection_program;guarded=self.r.guarded;state=self.r._initial_focus
  first=self.validate();self.assertTrue(first.accepted);self.assertIs(first.current.content,prepared.content)
  self.assertEqual(plan.checks,1);self.assertEqual(program.i,0);self.assertFalse(plan.retired);self.assertFalse(program.retired)
  self.assertIs(state.readback.content,prepared.content);self.assertEqual(state.readback.completed_ns,first.current.certificate.completed_ns)
  self.assertIsNone(state.accepted)
  second=self.validate();self.assertTrue(second.accepted);self.assertEqual(second.current.content.label,'Private')
  self.assertIs(state.accepted,first.current);self.assertEqual(program.i,1);self.assertEqual(plan.checks,1)
  third=self.validate();self.assertTrue(third.accepted);self.assertEqual(third.current.content.label,'Solo')
  self.assertIs(self.r.guarded,guarded);self.assertIs(self.r.plan,plan);self.assertIs(self.r._projection_program,program)
 def test_cold_card_final_check_hands_off_to_the_same_projection(self):
  self.r._begin_final_recheck = lambda: self.o.begin_observation(channel=self.channel, start_verification=True)
  original = self.r._invented_probe
  def cold_probe(guarded, **options):
   options['_start_current_menu_final_recheck']('supported_help')
   guarded.cold_end_return_ns = self.o._clock()
   result = original(guarded, **options)
   result['packet_end'] = {'packet_id': self.r.plans[-1].baseline_packet_id,
                           'pending': False, 'validated': True, 'identity_and_file_verified_at_end': True}
   return result
  self.r._invented_probe = cold_probe
  with patch('native.current_hmenu_read.compile_hmenu_read', return_value=None):
   prepared = self.prepare()
  ticket = self.r.final_recheck_ticket
  first = self.o.validate(ticket, channel=self.channel)
  self.assertTrue(first.accepted, first)
  self.assertIs(first.current.content, prepared.content)
  self.assertEqual(self.r.plan.checks, 0)
  self.assertEqual(self.r.last_verify_stage_timing['verification_route'], 'menu_cold_final_recheck')
  second = self.validate()
  self.assertTrue(second.accepted, second)
  self.assertEqual(second.current.content.label, 'Private')
  self.assertEqual(self.r.plan.checks, 0)
 def test_each_successful_prepare_rearms_only_new_exact_source(self):
  self.prepare();oldstate=self.r._initial_focus;old=self.r._projection_program;oldplan=self.r.plan
  self.assertTrue(self.validate().accepted);self.prepare();new=self.r._projection_program
  self.assertTrue(old.retired);self.assertTrue(oldplan.retired);self.assertIsNot(self.r._initial_focus,oldstate)
  self.assertTrue(self.validate().accepted);self.assertEqual(new.i,0);self.assertEqual(self.r.plan.checks,1)
 def test_first_plain_failure_never_calls_fast_or_reuses_preparation(self):
  self.prepare();program=self.r._projection_program;plan=self.r.plan;plan.complete=False
  self.assertFalse(self.validate().accepted);self.assertEqual(plan.checks,1);self.assertEqual(program.i,0)
  self.assertTrue(program.retired);self.assertTrue(plan.retired);self.assertIsNone(self.r._initial_focus)
  self.assertIsNone(self.r.prepared);self.assertFalse(self.validate().accepted);self.assertEqual(program.i,0)
 def test_initial_pin_after_failure_retires_minted_but_unaccepted_readback(self):
  self.prepare();program=self.r._projection_program;state=self.r._initial_focus
  self.r.after_pins=lambda n: (_ for _ in ()).throw(ValueError('after_source')) if n==4 else None
  result=self.validate();self.assertFalse(result.accepted);self.assertTrue(state.used);self.assertIsNone(self.o.current())
  self.assertTrue(program.retired);self.assertIsNone(self.r.prepared);self.assertIsNone(self.r._initial_focus)
 def test_initial_host_after_failure_retires(self):
  self.prepare();program=self.r._projection_program;calls=[]
  def host():
   calls.append(1)
   if len(calls)==2:raise ValueError('host_after')
  self.host=host;self.assertFalse(self.validate().accepted);self.assertTrue(program.retired);self.assertIsNone(self.r._initial_focus)
 def test_initial_complete_cannot_reset_overlong_request(self):
  self.now=1_000_000_000;self.o._clock=lambda:self.now;self.prepare();program=self.r._projection_program;check=self.r.plan.check
  def late(*a,**kw):
   result=check(*a,**kw);self.now+=1_500_000_001;return result
  self.r.plan.check=late;self.assertFalse(self.validate().accepted);self.assertTrue(program.retired);self.assertEqual(program.i,0)
 def test_outer_ttl_rejection_is_detected_before_any_fast_handoff(self):
  self.now=1_000_000_000;self.o._clock=lambda:self.now;self.prepare();program=self.r._projection_program;state=self.r._initial_focus
  self.r.after_pins=lambda n:setattr(self,'now',self.now+11_000_000_000) if n==4 else None
  result=self.validate();self.assertFalse(result.accepted);self.assertEqual(result.reason,'fence_expired_before_accept')
  # The outer issuer rejects after verify returns; reader has no notification.
  self.assertIs(self.r._projection_program,program);self.assertIsNotNone(state.readback)
  self.assertEqual(state.readback.completed_ns,1_000_000_000);self.assertIsNone(self.o.current())
  self.r.after_pins=lambda n:None
  self.assertFalse(self.validate().accepted);self.assertTrue(program.retired);self.assertEqual(program.i,0)
  self.assertIsNone(self.r._projection_program);self.assertIsNone(self.r._initial_focus)
 def test_gap_before_handoff_retires_initial_program(self):
  self.prepare();self.assertTrue(self.validate().accepted);program=self.r._projection_program
  self.o.invalidate('observation_gap',channel=self.channel);self.assertFalse(self.validate().accepted)
  self.assertTrue(program.retired);self.assertEqual(program.i,0)
 def test_equal_content_accepted_under_another_sequence_is_not_handoff(self):
  self.prepare();first=self.validate();self.assertTrue(first.accepted);program=self.r._projection_program;value=self.r.prepared;verify=self.o._verify
  self.o._verify=lambda request:request.complete(value.content,context_fingerprint=value.context_fingerprint,binding_fingerprint=value.binding_fingerprint)
  other=self.validate();self.assertTrue(other.accepted);self.assertIs(other.current.content,first.current.content)
  self.assertNotEqual(other.current.certificate.observation_seq,first.current.certificate.observation_seq)
  self.o._verify=verify;self.assertFalse(self.validate().accepted);self.assertTrue(program.retired);self.assertEqual(program.i,0)
 def test_initial_exact_references_are_checked_and_both_old_and_replacement_retire(self):
  for field in ('plan','prepared','_projection_program','context','guarded'):
   with self.subTest(field=field):
    self.prepare();program=self.r._projection_program;plan=self.r.plan
    replacement=SimpleNamespace() if field=='guarded' else copy.copy(getattr(self.r,field));setattr(self.r,field,replacement)
    self.assertFalse(self.validate().accepted);self.assertTrue(program.retired);self.assertTrue(plan.retired)
    if field=='_projection_program':self.assertTrue(replacement.retired)
    self.assertIsNone(self.r.prepared);self.assertIsNone(self.r._initial_focus)
    if field=='context':self.r.context=self.c
 def test_copied_or_missing_bookkeeping_never_downgrades_into_fast(self):
  for mode in ('copy','missing'):
   self.prepare();program=self.r._projection_program;state=self.r._initial_focus
   self.r._initial_focus=copy.copy(state) if mode=='copy' else None
   with self.subTest(mode=mode):self.assertFalse(self.validate().accepted);self.assertTrue(program.retired);self.assertEqual(program.i,0)
 def test_an_unissued_accepted_marker_cannot_skip_actual_handoff(self):
  self.prepare();self.assertTrue(self.validate().accepted);program=self.r._projection_program
  self.r._initial_focus.accepted=SimpleNamespace(certificate=object())
  self.assertFalse(self.validate().accepted);self.assertTrue(program.retired);self.assertEqual(program.i,0)
 def test_old_prepare_state_does_not_rearm_new_plan(self):
  self.prepare();state=self.r._initial_focus;old=self.r._projection_program;self.prepare();new=self.r._projection_program
  self.r._initial_focus=state;self.assertFalse(self.validate().accepted);self.assertTrue(old.retired);self.assertTrue(new.retired)
 def test_state_consumed_before_dispatch_and_exception_retires_all(self):
  self.prepare();program=self.r._projection_program;state=self.r._initial_focus
  def broken(*a,**kw):self.assertTrue(state.used);raise RuntimeError('native_failed')
  self.r.plan.check=broken;self.assertFalse(self.validate().accepted);self.assertTrue(program.retired);self.assertIsNone(self.r._initial_focus)
 def test_close_clears_initial_lifetime_and_retained_session(self):
  self.prepare();program=self.r._projection_program;plan=self.r.plan;session=self.r.session
  self.r.close();self.assertTrue(program.retired);self.assertTrue(plan.retired);self.assertTrue(session.closed);self.assertIsNone(self.r._initial_focus)
 def test_close_retire_error_still_closes_original_collector(self):
  self.prepare();program=self.r._projection_program;plan=self.r.plan;session=self.r.session
  error=RuntimeError('local_retire_failure')
  program.retire=lambda:(_ for _ in ()).throw(error)
  with self.assertRaises(RuntimeError) as caught:self.r.close()
  self.assertIs(caught.exception,error);self.assertTrue(plan.retired)
  self.assertTrue(session.closed);self.assertEqual(session.close_count,1)
  self.assertIsNone(self.r.session);self.assertIsNone(self.r.guarded);self.assertIsNone(self.r._initial_focus)
  self.assertTrue(self.r.close().complete)
 def test_close_retire_error_retains_pending_child_for_original_worker_retry(self):
  self.prepare();program=self.r._projection_program;session=self.r.session;guarded=self.r.guarded
  session.keep_child=True;error=RuntimeError('local_retire_failure')
  program.retire=lambda:(_ for _ in ()).throw(error)
  with self.assertRaises(RuntimeError) as caught:self.r.close()
  self.assertIs(caught.exception,error);self.assertEqual(session.close_count,1)
  self.assertIs(self.r.session,session);self.assertIs(self.r.guarded,guarded);self.assertIsNotNone(session.child)
  self.assertIsNone(self.r._projection_program);self.assertIsNone(self.r._initial_focus)
  session.keep_child=False;proof=self.r.close()
  self.assertTrue(proof.complete);self.assertEqual(session.close_count,2);self.assertIsNone(self.r.session);self.assertIsNone(self.r.guarded)
 def test_cleanup_attempts_each_retained_source_even_if_program_retire_raises(self):
  self.prepare();program=self.r._projection_program;plan=self.r.plan
  program.retire=lambda:(_ for _ in ()).throw(RuntimeError('retire_failed'))
  self.r.plan.complete=False;self.assertFalse(self.validate().accepted)
  self.assertTrue(plan.retired);self.assertIsNone(self.r.prepared);self.assertIsNone(self.r._projection_program);self.assertIsNone(self.r._initial_focus)

class TypedFenceLifetimeTests(unittest.TestCase):
 def test_typed_fence_in_invented_session_preserves_recipe_for_fresh_executor(self):
  s,c,recipe=whole_fixture();plan=recipe._fence;original_requests=plan._requests;original_saved=dict(recipe._io.saved);count=recipe._io.count
  recipe._require_owner(s,c);before=s.ends;checked=plan.check(s,max_seconds=.75)
  self.assertTrue(checked['complete'],checked.get('error'));self.assertEqual(s.ends,before+1)
  self.assertFalse(plan.retired);self.assertIs(plan._requests,original_requests)
  self.assertEqual(recipe._io.saved,original_saved);self.assertEqual(recipe._io.count,count)
  recipe._require_owner(s,c)
  with patch('time.monotonic',side_effect=lambda:s.now):
   fresh=refresh_focus_children(recipe,s,c,clock=lambda:s.now)
  self.assertTrue(fresh.complete,fresh.to_record().get('error'));self.assertFalse(plan.retired)

if __name__=='__main__':unittest.main(verbosity=2)
