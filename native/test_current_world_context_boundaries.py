import pathlib,sys,unittest,struct
from native.test_current_world_activity import Memory
from native import current_world_activity as m
class Independent(unittest.TestCase):
 def test_alias_context_or_parent_never_followed(self):
  for which in ('self','parent'):
   with self.subTest(which=which):
    x=Memory();context,returned=x.service_route();x.pack(context+8,'<Q',context if which=='self' else x.parent)
    with self.assertRaisesRegex(ValueError,'context_leaf_result_alias'):x.collect()
 def test_context_near_text_end_does_not_overread(self):
  x=Memory();target=m.TEXT_END-3;x.service_route(target=target);x.modules[target]=b'abc';res=x.collect()['context_boundary'];self.assertEqual(res['leaf_result_slot20_prefix_size'],3);self.assertEqual(res['leaf_result_slot20_prefix_hex'],'616263');self.assertIsNone(x.collect()['current_world'])
 def test_service_key_drift_recheck_aborts(self):
  x=Memory();x.service_route();original=x.module_read;counter=[0]
  def changed(rva,size):
   if rva==m.SERVICE_PROVIDER_KEY:
    counter[0]+=1
    if counter[0]==2:x.modules[rva]=struct.pack('<I',19)
   return original(rva,size)
  x.module_read=changed
  with self.assertRaisesRegex(ValueError,'dependency_changed'):x.collect()
 def test_pending_parent_wrong_type_never_proves_world(self):
  x=Memory();x.pack(x.parent,'<Q',0);result=x.collect(published=False);self.assertEqual(result['pending_parent']['state'],'pending_receiver_parent_type_unverified');self.assertNotIn('context_boundary',result);self.assertIsNone(result['current_world'])
if __name__=='__main__':unittest.main(verbosity=2)
