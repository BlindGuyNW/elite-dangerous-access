from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
import struct,unittest
from native.current_focus_literal_metadata import (refresh_literal_metadata,_collect,LiteralMetadataUnsupported)
from native.current_focus_runtime_dependencies import refresh_runtime_dependencies
from native.fixtures.current_focus_literal_test_fixture import fixture

class LiteralTests(unittest.TestCase):
    def run_case(self,setup=lambda *args:None,**kwargs):
        s,c,cap,p=fixture();setup(s,c,cap,p);events=[]
        r=refresh_literal_metadata(cap,s,c,emit=events.append,**kwargs).to_record()
        return s,c,cap,p,r,events
    def test_zero_changes_same_read_sequence_actual_count_but_different_begin_and_kind(self):
        s,c,cap,p=fixture();base=refresh_runtime_dependencies(cap._runtime,s,c).to_record();commands=p.commands
        s,c,cap,p,r,e=self.run_case()
        self.assertTrue(base['complete'],base.get('error'));self.assertTrue(r['complete'],r.get('error'))
        self.assertEqual([x for x in commands if x[0]!='begin'],[x for x in p.commands if x[0]!='begin'])
        self.assertNotEqual(commands[0],p.commands[0]);self.assertEqual(base['request_count'],r['request_count'])
        self.assertEqual(r['begin_reserved_max_commands'],r['request_count']+2)
        self.assertNotEqual(base['kind'],r['kind']);self.assertNotIn('all_remaining_fixed_bytes_equal',r)
        self.assertEqual(r['current_literal_metadata']['late_owned4_reads'],0);self.assertEqual(p.ends,1)
    def test_two_owners_changed_value_reverse_owned4_and_one_end(self):
        s,c,cap,p,r,e=self.run_case(lambda s,c,cap,p:p.put(cap._roles[0].node+24,struct.pack('<I',24)))
        self.assertTrue(r['complete'],r.get('error'));self.assertEqual(p.ends,1)
        m=r['current_literal_metadata'];self.assertEqual(m['changed_nodes'],1);self.assertEqual(m['changed_owned_aliases'],2)
        self.assertEqual(m['late_owned4_reads'],2);self.assertEqual(r['request_count'],r['begin_reserved_max_commands'])
        late=[x for x in e if x.get('phase')=='late_literal_opaque' and x['event']=='completed']
        self.assertEqual([x['request'][2] for x in late],[k[2] for k in reversed(cap._roles[0].owners)])
        self.assertTrue(all(x['request'][1]==4 for x in late));self.assertFalse(m['opaque_native_meaning_verified'])
        self.assertFalse(r['product_eligible']);self.assertFalse(r['lease_issued'])
    def test_current_owner_alias_disagreement_rejected(self):
        s,c,cap,p=fixture();role=cap._roles[0];seen=[0]
        def before(word,args):
            if word=='read' and tuple(map(int,args)) in role.owners:
                seen[0]+=1;p.put(role.node+24,struct.pack('<I',20+seen[0]))
        p.before=before;r=refresh_literal_metadata(cap,s,c).to_record()
        self.assertFalse(r['complete']);self.assertIn('current_alias_disagreement',r['error']['message']);self.assertEqual(p.ends,0)
    def test_late_change_and_same_object_definition_mutation_retire_source_fence(self):
        for which in ('late','role'):
            with self.subTest(which=which):
                s,c,cap,p=fixture();role=cap._roles[0];p.put(role.node+24,struct.pack('<I',24));fired=[False]
                def emit(e):
                    if e.get('phase')=='late_literal_opaque' and not fired[0]:
                        fired[0]=True
                        if which=='late':p.put(role.node+24,struct.pack('<I',25))
                        else:object.__setattr__(role,'node',role.node+8)
                r=refresh_literal_metadata(cap,s,c,emit=emit).to_record()
                self.assertFalse(r['complete']);self.assertNotIn('current_literal_metadata',r)
                self.assertTrue(cap._original._fence.retired)
    def test_fixed36_pointer_hash_length_and_characters_remain_fixed(self):
        for offset in (0,8,16,28,32,36,'chars'):
            with self.subTest(offset=offset):
                def setup(s,c,cap,p):
                    role=cap._roles[0]
                    if offset=='chars':p.put(role.char_key[0],b'SYMBOL')
                    else:p.put(role.node+offset,b'X')
                s,c,cap,p,r,e=self.run_case(setup);self.assertFalse(r['complete']);self.assertEqual(p.ends,0)
    def test_primitive_definition_snapshot_and_copied_role_fail(self):
        for mode in ('same_node','same_header','copy_roles','context'):
            with self.subTest(mode=mode):
                s,c,cap,p=fixture();role=cap._roles[0]
                if mode=='same_node':object.__setattr__(role,'node',role.node+8)
                elif mode=='same_header':object.__setattr__(role,'header',bytes(40))
                elif mode=='copy_roles':cap=replace(cap,_roles=(replace(role),))
                with self.assertRaises(LiteralMetadataUnsupported):cap._require_owner(s,object() if mode=='context' else c)
    def test_domain_suffix_dictionary_cannot_issue_literal_role(self):
        node,slot,chars=0x10000,0x20000,0x30000
        h=struct.pack('<QQQIIII',chars,0,0,3,0x123456,3,0)
        io=SimpleNamespace(saved={(node,40,slot,node,40):h,(chars,3,node,chars,3):b'abc'})
        fake={'candidates':[{'details':{'fabricated':{'domain':{'name':{'node':hex(node),'owner_slot':hex(slot),'text':'abc','hash24':0x123456}}}}}]}
        known,values,skipped=_collect(SimpleNamespace(_io=io),fake)
        self.assertEqual(dict(known),{});self.assertFalse(values)
    def test_raw_data_slot_omission_cannot_hide_value_ownership(self):
        from native.as3_catalog import decode_slot_rows
        base=0x10000000;s,t,owner,rows,node,chars=0x500000,0x510000,0x520000,0x530000,0x560000,0x570000
        c=t+0x28;raw=bytearray(64)
        struct.pack_into('<QqIIQ',raw,0,node,-1,9<<6|4,0x88,0x540000)
        row,=decode_slot_rows(bytes(raw),0);row.update(name='x',name_node=hex(node),namespace_pointer=hex(0x540000),row_address=hex(rows))
        h=struct.pack('<QQQIIII',chars,0,0,20,0x123456,1,0)
        saved={(s+0x28,8,owner,s,4096):struct.pack('<Q',t),(t,8,s+0x28,t,0xe8):struct.pack('<Q',base+0x04dfc0b0),
            (c,32,s+0x28,t,0x48):struct.pack('<4Q',0,0,rows,1),(rows,64,c+16,rows,64):bytes(raw),
            (node,40,rows,node,40):h,(chars,1,node,chars,1):b'x'}
        container={'address':hex(c),'slot_array':hex(rows),'own_count':1,'base_index':0,'parent_container':'0x0','retained_count':0,'slots':[]}
        cat={'kind':'as3_slot_catalog','instance':hex(s),'traits':hex(t),'containers':[container]}
        report={'candidates':[{'details':{'catalog':cat}}]};io=SimpleNamespace(saved=saved,session=SimpleNamespace(module_base=base))
        with self.assertRaisesRegex(LiteralMetadataUnsupported,'data_slot_coverage'):_collect(SimpleNamespace(_io=io),report)
        container.update(retained_count=1,slots=[row]);known,values,skipped=_collect(SimpleNamespace(_io=io),report)
        self.assertTrue(known);self.assertFalse(values) # unread value pointer is unknown, not an alias-free claim
    def test_worst_case_count_and_bytes_are_reserved_before_begin(self):
        from native import current_focus_children_refresh as core
        from native.current_focus_runtime_dependencies import _transform,MAX_STRING,LATE_LOCKS_REQUEST
        s,c,cap,p=fixture();o=cap._original;b=o._base_recipe
        proxy=SimpleNamespace(_roles=b._roles,_roster=b._roster,_base=b._base,_segments=o._segments,
            _objects=o._objects,_modules=o._modules,_text_refresh=b._text_refresh)
        program,_,_,_,expected,nbytes=core._plan(proxy);changed=_transform(cap._runtime,program)
        reserve=expected+len(changed)-len(program)+5+len(cap._runtime._field_keys)+sum(3*(5+4*len(x.recipe._wrappers)) for x in o._children)+cap.owner_count
        byte_reserve=(nbytes+sum(r[3] for r in changed)-sum(r[3] for r in program)
                      +2*(40+MAX_STRING)+8*len(cap._runtime._field_keys)
                      +LATE_LOCKS_REQUEST[1]+4*cap.owner_count)
        byte_reserve+=sum(3*(sum(k[1] for k in core.pending_recipe_keys(x.recipe))+4096) for x in o._children)
        for limit,value in (('MAX_REQUESTS',reserve-1),('MAX_BYTES',byte_reserve-1)):
            with self.subTest(limit=limit):
                with patch.object(core,limit,value):s,c,cap,p,r,e=self.run_case()
                self.assertFalse(r['complete']);self.assertEqual(p.commands,[])
        with patch.object(core,'MAX_REQUESTS',reserve),patch.object(core,'MAX_BYTES',byte_reserve):s,c,cap,p,r,e=self.run_case()
        self.assertTrue(r['complete'],r.get('error'))
    def test_late_deadline_partial_pipeline_and_bad_end_never_publish(self):
        for mode in ('clock','partial','end'):
            with self.subTest(mode=mode):
                s,c,cap,p=fixture();role=cap._roles[0];p.put(role.node+24,struct.pack('<I',24));now=[0.]
                def emit(e):
                    if mode=='clock' and e.get('phase')=='late_literal_opaque':now[0]=1.
                def before(word,args):
                    if mode=='partial' and word=='read' and tuple(map(int,args)) in role.owners:raise ValueError('fixture-stopped-during-pipeline')
                    if mode=='end' and word=='end':p.count+=1
                p.before=before;r=refresh_literal_metadata(cap,s,c,emit=emit,clock=lambda:now[0]).to_record()
                self.assertFalse(r['complete']);self.assertNotIn('current_literal_metadata',r);self.assertTrue(cap._original._fence.retired)
                if mode!='end':self.assertEqual(p.ends,0)
                if mode=='partial':self.assertTrue(s.connection_failed)
