import unittest
from unittest.mock import patch
from native.fixtures.current_focus_children_wire_test_fixture import fixture
from native.fixtures.current_focus_children_test_fixture import move
from native import current_focus_children_refresh as optimized
from native.current_focus_children_refresh import refresh_focus_children
class Additional(unittest.TestCase):
 def setUp(self):
  p=patch('subprocess.Popen',side_effect=AssertionError('process forbidden'));p.start();self.addCleanup(p.stop)
 def check_failed(self,s,r,p,result):
  self.assertFalse(result.complete);self.assertTrue(s.connection_failed);self.assertTrue(r._retired);self.assertEqual(p.ends,0);self.assertNotIn('children_group',result.to_record())
 def test_decoder_bad_flags_or_short_bytes_poison(self):
  for change in ('unstable','short','wrong_owner'):
   with self.subTest(change=change):
    s,c,r,p=fixture();move(s,r);old=s._next;fired=[]
    def corrupt():
     row=old()
     if not fired and s._pipelined is not None and row['kind']=='native_pending_sample':
      fired.append(True)
      if change=='unstable':row['payload']['double_read_equal']=False
      elif change=='short':row['payload']['bytes_hex']=''
      else:row['payload']['owner_address']='0x1'
     return row
    s._next=corrupt;result=refresh_focus_children(r,s,c)
    self.assertTrue(fired);self.check_failed(s,r,p,result)
 def test_direct_next_read_during_dispatch_is_detected(self):
  s,c,r,p=fixture();move(s,r);injected=[]
  def emit(event):
   if event.get('event')=='dispatched' and not injected:
    injected.append(True);line=s._pipelined[0].split()
    if line[0]=='read':s.read(*map(int,line[1:]))
    elif line[0]=='module':s.module_read(*map(int,line[1:]))
    else:raise AssertionError('unexpected first group')
  result=refresh_focus_children(r,s,c,emit=emit)
  self.assertTrue(injected);self.check_failed(s,r,p,result)
 def test_counter_type_mutations_inside_group_are_rejected(self):
  for field in ('command_id','pending_commands','io_count'):
   for convert in (float,lambda value:True):
    with self.subTest(field=field,conversion=convert):
     s,c,r,p=fixture();move(s,r);ios=[];original=optimized.ModuleWatchReads.__init__;fired=[]
     def capture(instance,*args,**kwargs):original(instance,*args,**kwargs);ios.append(instance)
     def emit(event):
      if event.get('event')=='dispatched' and not fired:
       fired.append(True);obj=ios[-1] if field=='io_count' else s;name='count' if field=='io_count' else field;setattr(obj,name,convert(getattr(obj,name)))
     with patch.object(optimized.ModuleWatchReads,'__init__',capture):result=refresh_focus_children(r,s,c,emit=emit)
     self.assertTrue(fired);self.assertIn('fixed_pipeline_accounting_disagrees',result.to_record()['error']['message']);self.check_failed(s,r,p,result)
 def test_end_inside_live_group_poison(self):
  s,c,r,p=fixture();move(s,r);injected=[]
  def emit(event):
   if event.get('event')=='dispatched' and not injected:injected.append(True);s.end()
  result=refresh_focus_children(r,s,c,emit=emit)
  self.assertTrue(injected);self.check_failed(s,r,p,result)
if __name__=='__main__':unittest.main(verbosity=2)
