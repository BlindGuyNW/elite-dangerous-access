from copy import deepcopy
import unittest
from native.current_home_select_predicate import read_current_home_select_predicate
from native.test_large_home_input import make_sources,read_link
from native.current_input_method_link import CARD_LEAF_CLASS

def setup():
 memory,scope,named=make_sources(CARD_LEAF_CLASS)
 memory._rename(memory.skin_t,'skins','HMenuGlowButtonSkin')
 memory.make_row(memory.button_rows+192,memory.extra_nodes['select'],memory.public_ns,11,3,memory.file)
 memory.pack(memory.leaf_values+96,'<I',6);memory.pack(memory.leaf_values+112,'<IIQ',21,0,memory.button_decl)
 candidate={'root_class':'MainMenuApp','root':deepcopy(scope['root']),'chain':deepcopy(memory.chain),
            'product_eligible':False,'target_mask_and_gate_pass':True,
            'details':{'input_route':{'chain':deepcopy(memory.chain)}}}
 return memory,scope,named,candidate

def invoke(m,s,n,c,*,flag=True,link=None):
 return read_current_home_select_predicate(m,candidate=c,focus_scope=s,named_original=n,
     input_method_link=read_link(m,s,n) if link is None else link,include_select_endpoint=flag)
def refresh_sources(m):
 from native.focus_manager_current import read_focus_manager_current
 from native.current_named_original_method import read_current_named_original_method
 from native.test_current_named_original_method import SELECTOR
 from native.as3_catalog import BUILD_ID
 prior=read_focus_manager_current(m.read,build_id=BUILD_ID,module_base=m.base,abc_file=m.file,file_owner_slot=m.slot,method=m.method,root=m.root,root_owner_slot=m.root_slot,root_class='MainMenuApp')
 scope=m.inspect(prior)
 named=read_current_named_original_method(m,build_id=BUILD_ID,module_base=m.base,item=scope['current_focus'],expected_class=CARD_LEAF_CLASS,selector=SELECTOR)
 return scope,named

def install_new_select_body(m, code):
 from native.test_focus_input_scope import u30
 bodies, runtime, mapping = m.alloc(9*8),m.alloc(9*80),m.alloc(24*4)
 m.data[bodies:bodies+8*8]=m.data[m.bodies:m.bodies+8*8]
 m.data[runtime:runtime+8*80]=m.data[m.runtime:m.runtime+8*80]
 m.data[mapping:mapping+23*4]=m.data[m.mapping:m.mapping+23*4]
 m.pack(m.abc+0x90,'<3Q',bodies,9,9);m.pack(m.file+0x130,'<3Q',runtime,9,9);m.pack(m.abc+0xa8,'<2Q',mapping,24)
 record=m.source+0x7500;header=b''.join(u30(v) for v in (23,1,1,11,12,len(code)))
 raw=header+code+b'\x00\x00';m.data[record:record+len(raw)]=raw
 m.pack(bodies+8*8,'<Q',record);m.pack(runtime+8*80+8,'<Q',record+len(raw));m.pack(mapping+23*4,'<I',8)
 m.pack(m.leaf_values+112,'<IIQ',23,0,m.button_decl)

class Tests(unittest.TestCase):
 def test_current_endpoint(self):
  m,s,n,c=setup();r=invoke(m,s,n,c);self.assertEqual(r['select_endpoint']['current_dispatch']['method_id'],21)
  self.assertEqual(r['select_endpoint']['binding']['offset_or_index'],3)
  for k in ('enabled','activation_available'):self.assertIsNone(r[k]);self.assertIsNone(r['select_endpoint'][k])
  for k in ('actual_invocation_verified','property_lookup_verified','product_eligible'):self.assertFalse(r[k]);self.assertFalse(r['select_endpoint'][k])
 def test_default_has_no_endpoint(self):
  m,s,n,c=setup();self.assertNotIn('select_endpoint',invoke(m,s,n,c,flag=False))
 def test_override_dispatch_reads_current_not_old_index(self):
  m,s,n,c=setup();m.pack(m.leaf_values+112,'<IIQ',22,0,m.declaring)
  dispatch=invoke(m,s,n,c)['select_endpoint']['current_dispatch']
  self.assertEqual(dispatch['method_id'],22);self.assertNotEqual(int(dispatch['declaration']['traits'],0),m.button_decl)
 def test_different_namespace_rejected(self):
  m,s,n,c=setup();m.pack(m.button_rows+192+24,'<Q',m.namespace_rows[561][2])
  with self.assertRaises(ValueError):invoke(m,s,n,c)
 def test_duplicate_exact_qname_rejected(self):
  m,s,n,c=setup();m.make_row(m.button_rows+384,m.extra_nodes['select'],m.public_ns,11,3,m.file)
  with self.assertRaises(ValueError):invoke(m,s,n,c)
 def test_changed_leaf_rejected(self):
  m,s,n,c=setup();m._rename(m.focus_t,'components','Other')
  with self.assertRaises(ValueError):invoke(m,s,n,c)
 def test_prior_packet_link_rejected(self):
  m,s,n,c=setup();link=read_link(m,s,n);m.session.packet_id+=1
  with self.assertRaises(ValueError):invoke(m,s,n,c,link=link)
 def test_packet_changes_inside_rejected(self):
  m,s,n,c=setup();link=read_link(m,s,n);orig=m.read;seen=[0]
  def read(*key):
   seen[0]+=1
   if seen[0]==100:m.session.packet_id+=1
   return orig(*key)
  m.read=read
  with self.assertRaises(ValueError):invoke(m,s,n,c,link=link)
 def test_inactive_branch_rejected(self):
  m,s,n,c=setup();m.pack(m.focus_s+0x160,'<B',0)
  with self.assertRaisesRegex(ValueError,'select_endpoint_branch_not_selected'):invoke(m,s,n,c)
 def test_endpoint_change_during_ledger_recheck_rejected(self):
  m,s,n,c=setup();link=read_link(m,s,n);original=m.read;changed=[False]
  def read(*key):
   raw=original(*key)
   if key[0]==m.leaf_values+96 and not changed[0]:
    m.data[m.profile_codes[21]]^=1;changed[0]=True
   return raw
  m.read=read
  with self.assertRaises(ValueError):invoke(m,s,n,c,link=link)
  self.assertTrue(changed[0])
 def test_budget_not_relaxed(self):
  m,s,n,c=setup();link=read_link(m,s,n)
  with self.assertRaises(ValueError):read_current_home_select_predicate(m,candidate=c,focus_scope=s,named_original=n,input_method_link=link,include_select_endpoint=True,max_reads=1)
 def test_original_select_symbols_and_no_execution(self):
  m,s,n,c=setup();install_new_select_body(m,bytes.fromhex('d030d066d90e48'));s,n=refresh_sources(m)
  ep=invoke(m,s,n,c)['select_endpoint'];self.assertIs(ep['function_executed'],False)
  ins=ep['instruction_symbols']['instructions'];self.assertTrue(any(x['name']=='getproperty' and x['multiname']['string']['text']=='_selectable' for x in ins))
 def test_unsupported_endpoint_opcode_fails_explicitly(self):
  m,s,n,c=setup();install_new_select_body(m,bytes.fromhex('ff'));s,n=refresh_sources(m)
  with self.assertRaisesRegex(ValueError,'opcode'):invoke(m,s,n,c)
 def test_flag_type_strict(self):
  m,s,n,c=setup()
  with self.assertRaises(ValueError):invoke(m,s,n,c,flag=1)
if __name__=='__main__':unittest.main(verbosity=2)
