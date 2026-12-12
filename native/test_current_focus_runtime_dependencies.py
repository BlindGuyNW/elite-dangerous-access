import json,struct,unittest
from dataclasses import replace
from native.current_focus_runtime_dependencies import (refresh_runtime_dependencies,_transform,_locks,_old_anchor_guard,_guard_request,_source_aliases,_protection_delegation,_subtract,
    RuntimeDependenciesUnsupported,LOCK_RVA,LATE_LOCKS_REQUEST)
from native.current_focus_children_refresh import _plan
from types import SimpleNamespace
from native.fixtures.current_focus_runtime_test_fixture import fixture,new_string

class DynamicTests(unittest.TestCase):
    def run_case(self,setup=lambda *args:None):
        s,c,cap,peer=fixture();setup(s,c,cap,peer)
        events=[];r=refresh_runtime_dependencies(cap,s,c,emit=events.append).to_record()
        return s,c,cap,peer,r,events
    def test_unchanged_and_changed_string_with_reader_lock_one_end(self):
        for changed in (False,True):
            with self.subTest(changed=changed):
                def setup(s,c,cap,p):
                    if changed:new_string(p,cap);p.put(s.module_base+LOCK_RVA,struct.pack('<2I',1,0))
                s,c,cap,p,r,events=self.run_case(setup)
                self.assertTrue(r['complete'],r.get('error'));self.assertEqual(p.ends,1)
                value=r['current_runtime_dependencies'];self.assertEqual(value['input_method_utf8'],'button' if changed else 'pointer')
                self.assertEqual(value['registry_fast_lock_raw'],int(changed))
                for k in ('product_eligible','projection_binding_verified','lease_issued','current_observation_issued'):self.assertFalse(r[k])
                done=[e for e in events if e['event']=='completed'];self.assertEqual(len(done),r['expected_request_count'])
                if changed:
                    self.assertFalse(any(e['kind']=='read' and e['request'][2:4]==[cap._field[0],cap._node[0]] for e in done))
                self.assertIs(cap._io.session,s)
                field_reads=[e for e in done if e['kind']=='read' and tuple(e['request']) in cap._field_keys]
                self.assertEqual(len(field_reads),4)
    def test_locks_reject_writer_slowbusy_and_malformed(self):
        for fast,slow in ((0xf0000000,0),(0,1),(0,0xf0000000)):
            with self.subTest(fast=fast,slow=slow):
                s,c,cap,p,r,e=self.run_case(lambda s,c,cap,p:p.put(s.module_base+LOCK_RVA,struct.pack('<2I',fast,slow)))
                self.assertFalse(r['complete']);self.assertTrue(cap._retired);self.assertEqual(p.ends,0)
        for raw in (None,b'123',bytearray(8)):
            with self.assertRaises(RuntimeDependenciesUnsupported):_locks(raw)
    def test_bad_length_utf8_nul_and_alias(self):
        setups=[lambda s,c,cap,p:new_string(p,cap,text=b'\xff'),
                lambda s,c,cap,p:new_string(p,cap,text=b'a\0'),
                lambda s,c,cap,p:new_string(p,cap,text=b'x'*257),
                lambda s,c,cap,p:new_string(p,cap,text=b''),
                lambda s,c,cap,p:p.q(cap._field[0],0x30100)]
        for setup in setups:
            with self.subTest(setup=setup):
                s,c,cap,p,r,e=self.run_case(setup);self.assertFalse(r['complete']);self.assertEqual(p.ends,0)
    def test_fixed_padding_still_rejects(self):
        s,c,cap,p,r,e=self.run_case(lambda s,c,cap,p:p.put(0x30108,b'CHANGED-EXACT-123'))
        self.assertFalse(r['complete']);self.assertEqual(p.ends,0)
    def test_old_node_char_anchor_and_cross_phase_aliases_are_rejected(self):
        s,c,cap,p=fixture();node,chars=new_string(p,cap)
        for key in (cap._node,cap._chars):
            with self.subTest(key=key),self.assertRaises(RuntimeDependenciesUnsupported):
                _old_anchor_guard(cap,SimpleNamespace(saved={key:b'x'}),node,chars)
        pending={'node_key':(node,40,cap._field[0],node,40),'chars_key':(chars,6,node,chars,6)}
        for phase in ('all_text','final_focus'):
            with self.subTest(phase=phase),self.assertRaises(RuntimeDependenciesUnsupported):
                _guard_request(cap,pending['chars_key'],{'runtime_input_pointer':struct.pack('<Q',node)},pending,phase)
    def test_clock_source_and_end_failure_after_new_roles_never_publish(self):
        for mode in ('clock','source','end'):
            with self.subTest(mode=mode):
                s,c,cap,p=fixture();new_string(p,cap);now=[0.];fired=[False]
                def emit(e):
                    if e.get('phase')=='current_runtime_dependencies' and not fired[0]:
                        fired[0]=True
                        if mode=='clock':now[0]=1.
                        elif mode=='source':cap._io.count+=1
                def before(word,args):
                    if word=='end' and mode=='end':p.q(cap._field[2],0xdead0000)
                p.before=before
                r=refresh_runtime_dependencies(cap,s,c,emit=emit,clock=lambda:now[0]).to_record()
                self.assertFalse(r['complete']);self.assertNotIn('current_runtime_dependencies',r);self.assertTrue(cap._retired)
                self.assertTrue(cap._original._fence.retired)
                if mode!='end':self.assertEqual(p.ends,0)
    def test_late_string_or_lock_change_retires_without_current_record(self):
        for which in ('field','header','chars','upper_readers','writer','slow'):
            with self.subTest(which=which):
                s,c,cap,p=fixture();node,chars=new_string(p,cap);events=[];fired=[False]
                def emit(e):
                    events.append(e)
                    if e.get('phase')=='late_runtime_dependencies' and not fired[0]:
                        fired[0]=True
                        if which=='field':p.q(cap._field[0],0x2a0000)
                        elif which=='header':p.put(node+24,struct.pack('<I',99))
                        elif which=='chars':p.put(chars,b'BUTTON')
                        else:
                            fast,slow={'upper_readers':(1<<24,0),'writer':(1<<28,0),'slow':(0,1)}[which]
                            p.put(s.module_base+LOCK_RVA,struct.pack('<2I',fast,slow))
                r=refresh_runtime_dependencies(cap,s,c,emit=emit).to_record()
                self.assertFalse(r['complete']);self.assertNotIn('current_runtime_dependencies',r);self.assertEqual(p.ends,0)
    def test_late_low_reader_count_change_preserves_current_string_and_end(self):
        s,c,cap,p=fixture()
        address=s.module_base+LOCK_RVA
        p.put(address,struct.pack('<2I',1,0))
        def before(word,args):
            if word=='module' and tuple(map(int,args))==LATE_LOCKS_REQUEST:
                p.put(address,bytes(8))
        p.before=before
        events=[]
        r=refresh_runtime_dependencies(cap,s,c,emit=events.append).to_record()
        self.assertTrue(r['complete'],r.get('error'))
        self.assertEqual(r['current_runtime_dependencies']['registry_fast_lock_raw'],1)
        self.assertEqual(p.raw(address,8),bytes(8))
        self.assertEqual(p.ends,1)
        verified=[tuple(row['request']) for row in events if row['kind']=='module' and row['event']=='completed']
        self.assertEqual(verified.count((LOCK_RVA,8)),1)
        self.assertEqual(verified.count(LATE_LOCKS_REQUEST),1)
    def test_wrapper_context_source_and_retired_plan_fail(self):
        for mode in ('context','source','retired','issuer'):
            with self.subTest(mode=mode):
                s,c,cap,p=fixture()
                if mode=='source':cap._io.saved[cap._field]=bytes(8)
                elif mode=='retired':cap.retire()
                elif mode=='issuer':cap=replace(cap,_issuer=object())
                r=refresh_runtime_dependencies(cap,s,object() if mode=='context' else c).to_record()
                self.assertFalse(r['complete']);self.assertEqual(p.ends,0)
    def test_unclassified_program_alias_and_source_conflict_rejected(self):
        s,c,cap,p=fixture();b=cap._original._base_recipe
        proxy=SimpleNamespace(_roles=b._roles,_roster=b._roster,_base=b._base,
            _segments=cap._original._segments,_objects=cap._original._objects,
            _modules=cap._original._modules,_text_refresh=b._text_refresh)
        program=_plan(proxy)[0]
        transformed=_transform(cap,program)
        self.assertTrue(all(not (r[0]=='read' and r[1] in (cap._node,cap._chars)) for r in transformed))
        missing=[r for r in program if not(r[0]=='read' and r[1]==cap._field)]
        with self.assertRaises(RuntimeDependenciesUnsupported):_transform(cap,missing)
    def test_extra_source_alias_or_partial_key_is_not_silently_delegated(self):
        s,c,cap,p=fixture();keys=tuple(k for k,_ in cap._source_keys)
        _source_aliases(cap._io,keys)
        for alias in ((cap._field[0],8,0x300000,*cap._field[3:]),
                      (cap._node[0],8,*cap._node[2:]),
                      (cap._chars[0],cap._chars[1],0x300000,*cap._chars[3:]),
                      (0x310000,8,cap._node[0]+8,0x310000,8)):
            with self.subTest(alias=alias),self.assertRaises(RuntimeDependenciesUnsupported):
                _source_aliases(SimpleNamespace(saved={**cap._io.saved,alias:b'x'*alias[1]}),keys)
    def test_implicit_object_vptr_focus_and_unclassified_protection_not_subtracted(self):
        s,c,cap,p=fixture();r=cap._original
        before=tuple(r._protected);after=_subtract(before,cap)
        from collections import Counter
        removed=Counter(before)-Counter(after)
        self.assertEqual(removed,Counter(((cap._node[0],cap._node[0]+40),
            (cap._chars[0],cap._chars[0]+cap._chars[1]),(cap._node[0],cap._node[0]+8))))
        obj=r._objects[0]
        r._objects=(replace(obj,address=cap._node[0],fields=((0x100,4),)),)
        with self.assertRaisesRegex(RuntimeDependenciesUnsupported,'protected_role_alias'):
            _protection_delegation(r,cap._field_keys,cap._node,cap._chars)
        r._objects=(obj,)
        role=r._base_recipe._roles[0]
        r._base_recipe._roles=(replace(role,address=cap._node[0]),)+r._base_recipe._roles[1:]
        with self.assertRaisesRegex(RuntimeDependenciesUnsupported,'protected_role_alias'):
            _protection_delegation(r,cap._field_keys,cap._node,cap._chars)
        r._base_recipe._roles=(role,)+r._base_recipe._roles[1:]
        r._protected=before+((cap._node[0]+8,cap._node[0]+16),)
        with self.assertRaisesRegex(RuntimeDependenciesUnsupported,'partition_guard_source_content_or_type_changed'):_subtract(r._protected,cap)
    def test_host_retirement_cascades_to_source_fence(self):
        s,c,cap,p=fixture();cap.retire()
        self.assertTrue(cap._original._fence.retired)
    def test_child_owner_module_and_extra_text_role_overlap_is_rejected_before_native(self):
        for mode in ('child_owner','module','text'):
            with self.subTest(mode=mode):
                s,c,cap,p=fixture();r=cap._original
                if mode=='child_owner':
                    child=r._children[0].recipe;role=child._roles[0];key=role.old_request
                    child._roles=(replace(role,old_request=(key[0],key[1],cap._node[0],key[3],key[4])),)+child._roles[1:]
                elif mode=='module':
                    # Deliberately invalid structural fixture, not a claim
                    # that a native image mapping can overlap this heap node.
                    r._io.modules[(cap._node[0]-s.module_base,40)]=bytes(40)
                else:
                    t=r._base_recipe._text_refresh
                    r._base_recipe._text_refresh=replace(t,baseline_other_exact_ranges=t.baseline_other_exact_ranges+((cap._node[0]+16,cap._node[0]+24),))
                with self.assertRaises(RuntimeDependenciesUnsupported):
                    _protection_delegation(r,cap._field_keys,cap._node,cap._chars)
                self.assertEqual(p.ends,0)

