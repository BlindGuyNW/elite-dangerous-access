import struct,unittest
from types import SimpleNamespace
from native.fixtures.current_focus_literal_test_fixture import fixture
from native.current_focus_literal_metadata import refresh_literal_metadata,_collect,LiteralMetadataUnsupported

class Independent(unittest.TestCase):
 def test_reserve_is_not_actual_completion_count_when_no_changes(self):
  s,c,cap,p=fixture(); result=refresh_literal_metadata(cap,s,c).to_record()
  self.assertTrue(result['complete'],result.get('error'))
  self.assertEqual(result['begin_reserved_max_commands']-result['request_count'],cap.owner_count)
  self.assertEqual(result['literal_observed_expected_commands'],result['request_count'])
  self.assertEqual(p.count,result['request_count']);self.assertEqual(p.ends,1)
 def test_changed_node_late_owner_pointer_change_rejected(self):
  s,c,cap,p=fixture();role=cap._roles[0];p.put(role.node+24,struct.pack('<I',24));hit=[]
  def before(word,args):
   if word=='read' and int(args[0])==role.node+24 and int(args[1])==4:
    hit.append(args);p.q(int(args[2]),int(args[3])+8)
  p.before=before; result=refresh_literal_metadata(cap,s,c).to_record()
  self.assertTrue(hit);self.assertFalse(result['complete']);self.assertNotIn('current_literal_metadata',result)
  self.assertTrue(cap._original._fence.retired);self.assertEqual(p.ends,0)
 def test_end_completed_commands_mismatch_rejected(self):
  s,c,cap,p=fixture();p.put(cap._roles[0].node+24,struct.pack('<I',24));hit=[]
  def before(word,args):
   if word=='end':hit.append(True);p.count+=1
  p.before=before; result=refresh_literal_metadata(cap,s,c).to_record()
  self.assertTrue(hit);self.assertFalse(result['complete']);self.assertNotIn('current_literal_metadata',result)
  self.assertTrue(cap._original._fence.retired)


class IndependentSource(unittest.TestCase):
 def test_suffix_path_cannot_be_literal_authority(self):
  node,slot,chars=0x100000,0x200000,0x300000
  h=bytearray(40);struct.pack_into('<Q',h,0,chars);struct.pack_into('<I',h,28,123);struct.pack_into('<I',h,32,3)
  k=(node,40,slot,node,40);ck=(chars,3,node,chars,3);rt=SimpleNamespace(_io=SimpleNamespace(saved={k:bytes(h),ck:b'abc'}))
  report={'candidates':[{'details':{'fabricated':{'domain':{'name':{'node':node,'owner_slot':slot,'text':'abc','hash24':123}}}}}]}
  known,values,unsupported=_collect(rt,report);self.assertNotIn(k,known);self.assertFalse(values)
 def test_role_same_object_other_fields_rejected(self):
  for field,value in [('owners',()),('parser_proofs_json','[]'),('literal',b'zzzzzz')]:
   with self.subTest(field=field):
    s,c,cap,peer=fixture(); role=cap._roles[0];object.__setattr__(role,field,value)
    with self.assertRaises(LiteralMetadataUnsupported):cap._require_owner(s,c)


