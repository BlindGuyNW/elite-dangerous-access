"""New owner policy tests. Canonicalizer alias changes are simulated explicitly."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
import unittest,copy
import native.current_children_recipe as mod
from native.module_watch import ModuleWatchReads
from native.current_menu_probe import Limits
from native.fixtures.current_focus_children_test_fixture import whole_fixture

class Tests(unittest.TestCase):
 def fixture(self):
  s,c,r=whole_fixture();s.begin(12000,750)
  io=ModuleWatchReads(s,Limits(max_requests=12000,max_seconds=.75));io.phase='owned_children'
  return s,c,r._children[0].recipe,io
 def pending(self,s,c,r,io,*,original=False):
  fn=mod._read_current_children if original else mod._read_current_children_packet_owner
  return fn(r,io,context=c,max_seconds=.75,_clock=lambda:s.now)
 def test_same_native_requests_values_owner_spans_end_and_default_shape(self):
  outputs=[]
  for original in (True,False):
   s,c,r,io=self.fixture();s.calls=[]
   p=self.pending(s,c,r,io,original=original);out=mod._finish_children_packets((p,),io,context=c)
   outputs.append((s.calls,out,io.count))
  self.assertEqual(outputs[0][0],outputs[1][0]);self.assertEqual(outputs[0][2],outputs[1][2])
  self.assertNotIn('local_owner_policy',outputs[0][1]['children'][0])
  self.assertEqual(outputs[1][1]['children'][0].pop('local_owner_policy'),mod._PACKET_OWNER_POLICY)
  self.assertEqual(outputs[0][1],outputs[1][1])
 def test_original_full_identity_still_runs_at_entry_and_before_after_end(self):
  counts=[];original=mod._ChildrenRecipe._require_owner
  for legacy in (True,False):
   s,c,r,io=self.fixture();calls=[]
   def full(*a):calls.append(s.packet_id);return original(*a)
   with patch.object(mod._ChildrenRecipe,'_require_owner',full):
    p=self.pending(s,c,r,io,original=legacy);mod._finish_children_packets((p,),io,context=c)
   counts.append(calls)
  self.assertEqual(len(counts[1]),3);self.assertIsNone(counts[1][-1]);self.assertIsNotNone(counts[1][-2])
  self.assertGreater(len(counts[0]),len(counts[1]))
 def test_raw_game_bool_float_path_change_and_context_mutation_reject(self):
  for field,value in (('pid',7.0),('creation',True),('path','C:/other.exe'),('context',True)):
   s,c,r,io=self.fixture();guard=mod._PacketOwnerGuard(mod._PACKET_OWNER_ISSUER,r,io,c)
   if field=='context':object.__setattr__(c,'generation',value)
   else:s.game[field]=value
   with self.subTest(field=field),self.assertRaises(mod.ChildrenUnsupported):guard.require(r,io,c)
 def test_guard_source_program_context_io_packet_and_clone_reject(self):
  for mode in ('snapshot','source_identity','base','build','fence','context','io','packet','clone'):
   s,c,r,io=self.fixture();g=mod._PacketOwnerGuard(mod._PACKET_OWNER_ISSUER,r,io,c)
   if mode=='snapshot':g._snapshot=tuple(list(g._snapshot))
   elif mode=='source_identity':r._identity=(float(r._identity[0]),*r._identity[1:])
   elif mode=='base':r._base=float(r._base)
   elif mode=='build':r._build='changed'
   elif mode=='fence':r._fence=copy.copy(r._fence)
   elif mode=='context':c=replace(c)
   elif mode=='io':io=ModuleWatchReads(s,Limits(max_requests=12000,max_seconds=.75))
   elif mode=='packet':s.packet_id=float(s.packet_id)
   else:g=copy.copy(g)
   with self.subTest(mode=mode),self.assertRaises(mod.ChildrenUnsupported):g.require(r,io,c)
 def test_private_issuer_and_dictionary_guard_do_not_dispatch(self):
  s,c,r,io=self.fixture();count=io.count
  with self.assertRaises(mod.ChildrenUnsupported):mod._PacketOwnerGuard(object(),r,io,c)
  with self.assertRaises(mod.ChildrenUnsupported):mod._read_current_children(r,io,context=c,_packet_owner_guard={})
  self.assertEqual(io.count,count)
 def test_persistent_alias_change_is_rejected_by_original_before_end_check(self):
  s,c,r,io=self.fixture();p=self.pending(s,c,r,io);real=mod.identity_key
  def changed(game):a,b,path=real(game);return a,b,path+'-alias-changed'
  ends=s.ends
  with patch.object(mod,'identity_key',changed),self.assertRaises(mod.ChildrenUnsupported):mod._finish_children_packets((p,),io,context=c)
  self.assertEqual(s.ends,ends);self.assertTrue(r._retired)
 def test_alias_change_during_end_is_rejected_by_original_after_end_check(self):
  s,c,r,io=self.fixture();p=self.pending(s,c,r,io);real=mod.identity_key;end=s.end
  state={'changed':False}
  def changed(game):
   a,b,path=real(game);return a,b,path+'-alias-changed' if state['changed'] else path
  def ending():result=end();state['changed']=True;return result
  s.end=ending
  with patch.object(mod,'identity_key',changed),self.assertRaises(mod.ChildrenUnsupported):mod._finish_children_packets((p,),io,context=c)
  self.assertTrue(r._retired)
 def test_transient_alias_that_reverts_is_explicitly_outside_per_read_contract(self):
  real=mod.identity_key
  for original in (True,False):
   s,c,r,io=self.fixture();state={'changed':False}
   def changed(game):
    a,b,path=real(game);return a,b,path+'-alias-changed' if state['changed'] else path
   s.hook=lambda:state.update(changed=True)
   with patch.object(mod,'identity_key',changed):
    if original:
     with self.assertRaises(mod.ChildrenUnsupported):self.pending(s,c,r,io,original=True)
    else:
     p=self.pending(s,c,r,io);s.hook=lambda:None;state['changed']=False
     self.assertTrue(mod._finish_children_packets((p,),io,context=c)['complete'])
 def test_original_bad_end_value_owner_budget_and_age_guards_still_reject(self):
  for mode in ('end','value','owner','budget','age'):
   s,c,r,io=self.fixture()
   if mode=='budget':
    with self.assertRaises(mod.ChildrenUnsupported):mod._read_current_children_packet_owner(r,io,context=c,max_reads=1,_clock=lambda:s.now)
    continue
   if mode=='value':s.write(r._skin.display,b'bad!!!!!')
   if mode=='owner':s.q(r._skin.owner_slot,1234);s.owner_on_read=True
   if mode in ('value','owner'):
    with self.assertRaises(Exception):self.pending(s,c,r,io)
    continue
   p=self.pending(s,c,r,io)
   if mode=='end':s.bad_end=True
   else:s.now=1.0
   with self.assertRaises(mod.ChildrenUnsupported):mod._finish_children_packets((p,),io,context=c)
 def test_pending_cannot_replace_or_drop_its_enrolled_guard_or_typed_packet(self):
  for mode in ('drop','drop_all','clone','packet','context'):
   s,c,r,io=self.fixture();p=self.pending(s,c,r,io)
   if mode=='drop':p._packet_owner_guard=None
   elif mode=='drop_all':
    for name in ('_packet_owner_guard','_owner_guard_snapshot','_local_owner_policy'):delattr(p,name)
   elif mode=='clone':p._packet_owner_guard=copy.copy(p._packet_owner_guard)
   elif mode=='packet':p.packet=float(p.packet)
   else:c=replace(c)
   with self.subTest(mode=mode),self.assertRaises(mod.ChildrenUnsupported):mod._finish_children_packets((p,),io,context=c)
   self.assertTrue(r._retired)
 def test_new_pending_type_cannot_be_downgraded_to_the_legacy_layout(self):
  s,c,r,io=self.fixture();p=self.pending(s,c,r,io)
  self.assertIs(type(p),mod._PacketOwnedPendingChildren)
  with self.assertRaises(TypeError):p.__class__=mod._PendingChildren
 def test_factory_binds_before_after_full_raw_context_and_source_identity(self):
  full=mod._ChildrenRecipe._require_owner
  for mode in ('raw','context','both','packet','source_base'):
   s,c,r,io=self.fixture();count=io.count
   def changing(*args):
    result=full(*args)
    if mode in ('raw','both'):s.game['pid']=8
    if mode in ('context','both'):object.__setattr__(c,'pid',8)
    if mode=='packet':s.packet_id+=1
    if mode=='source_base':r._base+=8
    return result
   with self.subTest(mode=mode),patch.object(mod._ChildrenRecipe,'_require_owner',changing),self.assertRaises(mod.ChildrenUnsupported):
    mod._PacketOwnerGuard(mod._PACKET_OWNER_ISSUER,r,io,c)
   self.assertEqual(io.count,count)

if __name__=='__main__':unittest.main(verbosity=2)
