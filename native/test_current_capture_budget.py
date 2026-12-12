"""Invented protocol/clock cases; no real-time, OS read, or game claim."""
import json
import unittest
from unittest.mock import patch
from native.fixtures.current_selected_projection_test_fixture import literal_fixture,observe
from native.current_literal_projection import refresh_literal_selected_projection
from native.current_focus_children_refresh import refresh_focus_children
from native.fixtures.current_focus_children_wire_test_fixture import fixture as wire_fixture
from native.fixtures.current_focus_children_test_fixture import move

class CaptureBudgetTests(unittest.TestCase):
 def setUp(self):
  self.s,self.c,self.cap,self.peer,self.p=literal_fixture();self.calls=[];self.stopped=False
  timer=patch('time.monotonic',side_effect=lambda:self.s.now);timer.start();self.addCleanup(timer.stop)
  deny=patch('subprocess.Popen',side_effect=AssertionError('process_forbidden'));deny.start();self.addCleanup(deny.stop)
 def refresh(self,**kw):
  def callback(prepared,binding):self.calls.append((prepared,binding));return None
  return refresh_literal_selected_projection(self.p,self.s,self.c,source_gate=kw.pop('source_gate',lambda stage:True),
   host_gate=kw.pop('host_gate',lambda stage:True),stop=lambda:self.stopped,
   on_prepared=kw.pop('on_prepared',callback),clock=lambda:self.s.now,**kw)
 def delay_end(self,at):
  def before(word,args):
   if word=='end':self.s.now=at
  self.peer.before=before
 def test_capture_above_old_bound_preserves_exact_request_prepared_end_pair(self):
  self.delay_end(.8);pairs=[]
  def verifier(request):
   def cb(prepared,binding):
    self.calls.append((prepared,binding))
    return request.complete(prepared.content,context_fingerprint=prepared.context_fingerprint,binding_fingerprint=prepared.binding_fingerprint)
   ticket=self.refresh(request=request,on_prepared=cb);pair=ticket.take();pairs.append(pair)
   self.assertEqual(ticket._attempt.native_started,0.)
   self.assertEqual(ticket._attempt.completed,.8)
   return pair.readback
  result,_=observe(self,verifier)
  self.assertTrue(result.accepted,result);self.assertEqual(self.peer.ends,1);self.assertEqual(len(self.calls),1)
  self.assertIs(result.current.content,pairs[0].prepared.content)
  self.assertIs(pairs[0].readback.content,pairs[0].prepared.content)
  self.assertEqual(self.peer.commands[0][0],'begin');self.assertEqual(self.peer.commands[0][1][-1],'1000')
 def test_pending_children_age_above_old_bound_uses_new_explicit_capture_policy(self):
  self.delay_end(.9);ticket=self.refresh();self.assertIsNotNone(ticket.take());a=ticket._attempt
  self.assertEqual(a.end['commands'],a.io.count);self.assertEqual(self.peer.ends,1)
  self.assertEqual(a.completed,.9)
 def test_exact_or_over_one_second_rejected_after_end_without_callback(self):
  for at in (1.,1.001):
   with self.subTest(at=at):
    self.s,self.c,self.cap,self.peer,self.p=literal_fixture();self.calls=[];self.delay_end(at)
    with self.assertRaises(Exception):self.refresh()
    self.assertEqual(self.calls,[]);self.assertTrue(self.p._retired);self.assertTrue(self.cap._original._fence.retired)
 def test_before_end_deadline_rejects_without_native_end(self):
  def emit(row):
   if row.get('phase')=='children:4' and row.get('event')=='completed' and row.get('request_id')==130:self.s.now=1.
  with self.assertRaises(Exception):self.refresh(emit=emit)
  self.assertEqual(self.peer.ends,0);self.assertEqual(self.calls,[]);self.assertTrue(self.p._retired)
 def test_real_decoder_begin_echo_mismatch_or_noninteger_rejected(self):
  for value in (750,999,1000.0,True):
   with self.subTest(value=repr(value)):
    self.s,self.c,self.cap,self.peer,self.p=literal_fixture();self.calls=[];original=self.peer.write
    def write(text):
     n=original(text)
     if text.startswith('begin '):
      raw=json.loads(self.s.messages.get_nowait());raw['payload']['max_elapsed_ms']=value
      self.s.messages.put(json.dumps(raw)+'\n')
     return n
    with patch.object(self.peer,'write',side_effect=write),self.assertRaises(Exception):self.refresh()
    self.assertEqual(self.peer.commands,[('begin',self.peer.commands[0][1])]);self.assertEqual(self.peer.commands[0][1][-1],'1000')
    self.assertEqual(self.peer.ends,0);self.assertEqual(self.calls,[])
 def test_host_source_time_before_capture_still_one_point_five(self):
  def source(stage):self.s.now=1.5;return True
  with self.assertRaisesRegex(Exception,'request_deadline'):self.refresh(source_gate=source)
  self.assertEqual(self.peer.commands,[]);self.assertTrue(self.p._retired)
 def test_host_after_gate_exceeding_outer_span_discards_staged_pair(self):
  self.delay_end(.8)
  def host(stage):
   if stage=='after':self.s.now=1.5
   return True
  with self.assertRaisesRegex(Exception,'request_deadline'):self.refresh(host_gate=host)
  self.assertEqual(len(self.calls),1);self.assertTrue(self.p._retired)
 def test_after_end_proof_age_point_seven_five_still_rejects(self):
  # Request=0.75<1.0 and outer<1.5: only unchanged post-end age rejects.
  ticket=self.refresh();a=ticket._attempt;self.assertEqual(a.completed,0.)
  self.s.now=.75
  with self.assertRaisesRegex(Exception,'receipt_expired'):ticket.take()
  self.assertIsNone(a.pair);self.assertTrue(self.p._retired)
 def test_after_end_age_below_point_seven_five_may_take_without_timestamp_reset(self):
  ticket=self.refresh();a=ticket._attempt;self.s.now=.749
  self.assertIsNotNone(ticket.take());self.assertEqual(a.completed,0.)
 def test_proof_build_delay_point_seven_five_is_not_capture_budget(self):
  import native.current_literal_projection as module
  original=module._seal_literal_proof
  def slow(*a,**kw):
   proof=original(*a,**kw);self.s.now=.75;return proof
  with patch.object(module,'_seal_literal_proof',side_effect=slow),self.assertRaises(Exception):self.refresh()
  self.assertEqual(self.calls,[]);self.assertTrue(self.p._retired)
 def test_stop_at_longer_capture_still_blocks_before_callback(self):
  def before(word,args):
   if word=='end':self.s.now=.8;self.stopped=True
  self.peer.before=before
  with self.assertRaises(Exception):self.refresh()
  self.assertEqual(self.calls,[]);self.assertTrue(self.p._retired)
 def test_fixed_owner_change_is_not_permitted_by_larger_capture(self):
  # Exact original fixed byte remains mandatory, independently of the clock.
  self.peer.put(self.cap._original._segments[-1].request[0],b'!')
  with self.assertRaises(Exception):self.refresh()
  self.assertEqual(self.calls,[]);self.assertEqual(self.peer.ends,0)

if __name__=='__main__':unittest.main()
