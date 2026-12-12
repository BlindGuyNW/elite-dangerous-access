"""Portable invented literal/projection tests, never actual compiler issuance."""
import unittest,struct,copy
from unittest.mock import patch
from native.fixtures.current_selected_projection_test_fixture import literal_fixture as fixture,change_opaque,observe
from native.current_literal_projection import refresh_literal_selected_projection
from native.fixtures.current_focus_children_test_fixture import move

class LiteralProjectionTests(unittest.TestCase):
 def setUp(self):
  self.s,self.c,self.cap,self.peer,self.p=fixture();self.calls=[];self.stopped=False
  self.timer=patch('time.monotonic',side_effect=lambda:self.s.now);self.timer.start();self.addCleanup(self.timer.stop)
  self.process=patch('subprocess.Popen',side_effect=AssertionError('process_forbidden'));self.process.start();self.addCleanup(self.process.stop)
 def refresh(self,**kw):
  def callback(prepared,binding):self.calls.append((prepared,binding));return None
  return refresh_literal_selected_projection(self.p,self.s,self.c,source_gate=kw.pop('source_gate',lambda stage:True),
   host_gate=kw.pop('host_gate',lambda stage:True),stop=kw.pop('stop',lambda:self.stopped),
   on_prepared=kw.pop('on_prepared',callback),clock=lambda:self.s.now,**kw)
 def test_one_same_actual_end_nonce_io_for_runtime_literal_and_projection(self):
  change_opaque(self.peer,self.cap);move(self.s,self.cap._original)
  ticket=self.refresh();a=ticket._attempt;pair=ticket.take();lp=a._literal_proof;rp=a._runtime_proof
  self.assertEqual(self.peer.ends,1);self.assertEqual(pair.prepared.content.label,'F2')
  for proof in (lp,rp):
   self.assertIs(proof._io,a.io);self.assertIs(proof._end,a.end);self.assertIs(proof._nonce,a.nonce)
   self.assertIs(proof._original,self.cap._original);self.assertIs(proof._runtime,self.cap._runtime)
  self.assertIs(lp._literal,self.cap);self.assertIs(pair.binding._literal_validation,lp)
  self.assertEqual(lp.to_record()['late_owned4_reads'],2)
  self.assertFalse(pair.prepared.product_eligible);self.assertIsNone(pair.prepared.content.enabled)
 def test_opaque_current_does_not_change_prepared_or_fingerprints(self):
  first=self.refresh().take();self.s,self.c,self.cap,self.peer,self.p=fixture();change_opaque(self.peer,self.cap)
  second=self.refresh().take();self.assertEqual(first.prepared,second.prepared)
  self.assertNotEqual(first.binding._literal_validation._values,second.binding._literal_validation._values)
  self.assertEqual(first.binding.to_record()['binding_fingerprint'],second.binding.to_record()['binding_fingerprint'])
 def test_unchanged_and_changed_reserved_limit_exact_actual_end_counts(self):
  ticket=self.refresh();a=ticket._attempt;self.assertEqual(a.end['commands'],a.io.count);ticket.take()
  self.s,self.c,self.cap,self.peer,self.p=fixture();change_opaque(self.peer,self.cap)
  b=self.refresh()._attempt;self.assertEqual(b.end['commands'],b.io.count);self.assertEqual(b.io.count,a.io.count+2)
 def test_private_program_clone_and_wrong_session_context_rejected(self):
  for mode in ('clone','session','context'):
   self.s,self.c,self.cap,self.peer,self.p=fixture()
   if mode=='clone':self.p=copy.copy(self.p)
   if mode=='session':self.s=copy.copy(self.s)
   if mode=='context':self.c=copy.copy(self.c)
   with self.subTest(mode=mode),self.assertRaises(Exception):self.refresh()
 def test_source_role_or_final_vector_mutation_rejected(self):
  for mode in ('role','vector'):
   self.s,self.c,self.cap,self.peer,self.p=fixture()
   if mode=='role':object.__setattr__(self.cap._roles[0],'literal',b'forged')
   else:self.p._program=tuple(reversed(self.p._program))
   with self.subTest(mode=mode),self.assertRaises(Exception):self.refresh()
   self.assertEqual(self.peer.ends,0)
 def test_literal_text_and_preserved_header_bytes_still_fixed(self):
  for mode in ('text','pointer','length','other'):
   self.s,self.c,self.cap,self.peer,self.p=fixture();r=self.cap._roles[0]
   address={'text':r.char_key[0],'pointer':r.node,'length':r.node+32,'other':r.node+28}[mode]
   self.peer.put(address,b'X')
   with self.subTest(mode=mode),self.assertRaises(Exception):self.refresh()
   self.assertEqual(self.peer.ends,0)
 def test_local_fresh_ledger_end_and_cold_role_tamper_before_take_rejected(self):
  for mode in ('ledger','end','role'):
   self.s,self.c,self.cap,self.peer,self.p=fixture();ticket=self.refresh();a=ticket._attempt
   if mode=='ledger':a.io.saved[next(iter(a.io.saved))]=b'bad'
   elif mode=='end':a.end['commands']+=1
   else:object.__setattr__(self.cap._roles[0],'header',bytes(40))
   with self.subTest(mode=mode),self.assertRaises(Exception):ticket.take()
 def test_callback_deadline_stop_gate_and_ticket_one_shot(self):
  for mode in ('deadline','stop','source','host'):
   self.s,self.c,self.cap,self.peer,self.p=fixture();self.stopped=False
   def callback(*_):
    if mode=='deadline':self.s.now=1.0
    if mode=='stop':self.stopped=True
   kw={'on_prepared':callback}
   if mode in ('source','host'):kw[mode+'_gate']=lambda stage:stage=='before'
   with self.subTest(mode=mode),self.assertRaises(Exception):self.refresh(**kw)
   self.assertTrue(self.p._retired);self.assertTrue(self.cap._original._fence.retired)
  self.s,self.c,self.cap,self.peer,self.p=fixture();self.stopped=False
  ticket=self.refresh();ticket.take()
  with self.assertRaises(Exception):ticket.take()
 def test_dictionary_missing_clone_and_previous_attempt_proof_rejected(self):
  import native.current_literal_projection as mod
  real=mod._seal_literal_proof
  old=self.refresh()._attempt._literal_proof
  for mode in ('dictionary','missing','clone','previous'):
   self.s,self.c,self.cap,self.peer,self.p=fixture();self.calls=[]
   def seal(*a,**kw):
    proof=real(*a,**kw)
    return {'dictionary':proof.to_record(),'missing':None,'clone':copy.copy(proof),'previous':old}[mode]
   with self.subTest(mode=mode),patch.object(mod,'_seal_literal_proof',side_effect=seal),self.assertRaises(Exception):self.refresh()
   self.assertFalse(self.calls)
   self.assertTrue(self.p._retired)
 def test_actual_current_request_completion_is_same_prepared_and_one_shot(self):
  pairs=[]
  def verifier(request):
   def callback(prepared,binding):return request.complete(prepared.content,context_fingerprint=prepared.context_fingerprint,binding_fingerprint=prepared.binding_fingerprint)
   pair=self.refresh(request=request,on_prepared=callback).take();pairs.append(pair);return pair.readback
  result,owner=observe(self,verifier)
  self.assertTrue(result.accepted,result);self.assertIs(result.current.content,pairs[0].prepared.content)
  self.assertIs(pairs[0].readback.content,pairs[0].prepared.content)
 def test_another_current_request_cannot_replace_bound_literal_request(self):
  errors=[]
  def verifier(request):
   def callback(prepared,binding):
    readbacks=[]
    def other(q):
     rb=q.complete(prepared.content,context_fingerprint=prepared.context_fingerprint,binding_fingerprint=prepared.binding_fingerprint)
     readbacks.append(rb);return rb
    accepted,_=observe(self,other);self.assertTrue(accepted.accepted)
    return readbacks[0]
   try:return self.refresh(request=request,on_prepared=callback).take().readback
   except Exception as e:errors.append(e);raise
  result,_=observe(self,verifier)
  self.assertFalse(result.accepted);self.assertTrue(errors);self.assertTrue(self.p._retired)
  self.assertIn('callback_readback_not_current_request',errors[0].record['error']['message'])
 def test_proof_creation_cpu_remains_inside_original_deadline(self):
  import native.current_literal_projection as mod
  real=mod._seal_literal_proof
  def slow(*a,**kw):
   proof=real(*a,**kw);self.s.now=.75;return proof
  with patch.object(mod,'_seal_literal_proof',side_effect=slow),self.assertRaises(Exception):self.refresh()
  self.assertTrue(self.p._retired);self.assertTrue(self.cap._original._fence.retired)
 def test_each_consolidated_original_guard_condition_remains_required(self):
  for mode in ('runtime_retired','baseline_retired','descriptor_retired','baseline_context','descriptor_context',
   'runtime_identity','baseline_identity','descriptor_row','cold_source','partition','source_count'):
   self.s,self.c,self.cap,self.peer,self.p=fixture();rp=self.p._runtime_program;d=self.p._descriptor
   if mode=='runtime_retired':rp._retired=True
   elif mode=='baseline_retired':rp._baseline._retired=True
   elif mode=='descriptor_retired':d._retired=True
   elif mode=='baseline_context':rp._baseline._context=copy.copy(self.c)
   elif mode=='descriptor_context':d._context=copy.copy(self.c)
   elif mode=='runtime_identity':rp._identity_json='{}'
   elif mode=='baseline_identity':rp._baseline._identity_json='{}'
   elif mode=='descriptor_row':object.__setattr__(d._rows[0],'label','forged')
   elif mode=='cold_source':self.cap._original._io.saved[next(iter(self.cap._original._io.saved))]=b'changed'
   elif mode=='partition':object.__setattr__(self.cap._runtime,'_proof_json','{}')
   elif mode=='source_count':self.cap._original._io.count+=1
   with self.subTest(mode=mode),self.assertRaises(Exception):self.refresh()
   self.assertEqual(self.peer.ends,0)
 def test_same_literal_clone_injected_at_executor_boundary_rejected(self):
  from native import current_focus_children_refresh as core
  real=core.refresh_focus_children;clone=copy.copy(self.cap)
  def wrong(*a,**kw):kw['_literal_metadata']=clone;return real(*a,**kw)
  with patch.object(core,'refresh_focus_children',side_effect=wrong),self.assertRaises(Exception) as caught:self.refresh()
  self.assertIn('executor_literal_source_changed',caught.exception.record['error']['message'])
  self.assertEqual(self.peer.ends,0)
 def test_actual_transformed_role_vector_cannot_be_relabelled(self):
  from native import current_focus_literal_metadata as mod
  real=mod._LiteralRun
  def wrong(*a,**kw):
   state=real(*a,**kw);rows=list(state.program);row=list(rows[0]);row[-1]='invented_role';rows[0]=tuple(row);state.program=rows;return state
  with patch.object(mod,'_LiteralRun',side_effect=wrong),self.assertRaises(Exception) as caught:self.refresh()
  self.assertIn('transformed_program_disagrees',caught.exception.record['error']['message'])
  self.assertEqual(self.peer.ends,0)
 def test_issued_proof_primitive_values_cannot_change_before_take(self):
  for field,value in (('_values',()),('_changed',()),('_at',.25)):
   self.s,self.c,self.cap,self.peer,self.p=fixture();change_opaque(self.peer,self.cap)
   ticket=self.refresh();object.__setattr__(ticket._attempt._literal_proof,field,value)
   with self.subTest(field=field),self.assertRaises(Exception):ticket.take()
 def test_same_numeric_value_wrong_type_is_not_the_same_ledger_or_proof(self):
  for mode in ('read_address','read_owner','module','object','object_field','literal_packet','runtime_packet','runtime_key','runtime_header'):
   self.s,self.c,self.cap,self.peer,self.p=fixture();ticket=self.refresh();a=ticket._attempt
   if mode in ('read_address','read_owner'):
    key=next(iter(a.io.saved));offset=0 if mode=='read_address' else 2
    changed=list(key);changed[offset]=float(changed[offset]);changed=tuple(changed)
    a.io.saved={changed if k==key else k:v for k,v in a.io.saved.items()}
   elif mode=='module':a.io.modules={(float(k[0]),k[1]):v for k,v in a.io.modules.items()}
   elif mode.startswith('object'):
    key=next(iter(a.io.objects));changed=list(key)
    if mode=='object':changed[0]=float(changed[0])
    else:changed[2]=tuple((float(o),n) for o,n in changed[2])
    a.io.objects={tuple(changed) if k==key else k:v for k,v in a.io.objects.items()}
   elif mode=='literal_packet':object.__setattr__(a._literal_proof,'_packet',float(a._literal_proof._packet))
   elif mode=='runtime_packet':object.__setattr__(a._runtime_proof,'_packet',float(a._runtime_proof._packet))
   elif mode=='runtime_key':
    key=a._runtime_proof._node_key;object.__setattr__(a._runtime_proof,'_node_key',(float(key[0]),*key[1:]))
   else:object.__setattr__(a._runtime_proof,'_header',bytearray(a._runtime_proof._header))
   with self.subTest(mode=mode),self.assertRaises(Exception):ticket.take()
   self.assertTrue(self.p._retired)
 def test_retained_expected_vector_rejects_float_bool_and_mutable_bytes(self):
  for mode in ('float','bool','bytearray'):
   self.s,self.c,self.cap,self.peer,self.p=fixture();rows=list(self.p._program);row=list(rows[0])
   if mode=='bytearray':
    index=next(i for i,r in enumerate(rows) if type(r[2])is bytes)
    row=list(rows[index]);row[2]=bytearray(row[2]);rows[index]=tuple(row)
   else:
    args=list(row[1]);args[0]=float(args[0]) if mode=='float' else bool(args[0]);row[1]=tuple(args);rows[0]=tuple(row)
   self.p._program=tuple(rows)
   with self.subTest(mode=mode),self.assertRaises(Exception):self.refresh()
   self.assertEqual(self.peer.ends,0)
