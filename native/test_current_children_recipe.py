"""Invented owned memory only. No process, Popen, game or collector execution."""
from dataclasses import replace
import json
import struct
import unittest

from elite_access.product_provider import ProductContext
from native.as3_catalog import BUILD_ID
from native.current_menu_probe import Limits, VT
from native.current_read_fence import CurrentReadFence
from native.module_watch import ModuleWatchReads
from native.current_children_recipe import (
    ChildrenUnsupported, _NamedSkin, _RequiredWrapper, _ChildrenRecipe,
    _PendingChildren, _compile_owned_children, _read_current_children,
    _finish_children_packet, _node_requests)


class OwnedSession:
    def __init__(self):
        self.game={'pid':1,'creation':2,'path':'C:/owned-invented.exe'}
        self.build_id=BUILD_ID; self.module_base=0x10000000; self.module_size=0x10000000
        self.packet_id=1; self.command_id=1; self.pending_commands=0; self._pipelined=None
        self.closed=self.connection_failed=False
        self.mem={};self.calls=[];self.anchors={};self.before=None;self.end_patch={};self.ends=0

    def put(self,address,raw):
        self.mem.update({address+i:b for i,b in enumerate(raw)})

    def q(self,address,value): self.put(address,struct.pack('<Q',value))

    def read(self,*key):
        if self.before is not None:self.before(len(self.calls)+1,key)
        self.calls.append(key)
        address,size,slot,owner,span=key
        assert self.packet_id is not None
        assert owner <= address < address+size <= owner+span
        if bytes(self.mem[slot+i] for i in range(8)) != struct.pack('<Q',owner):
            raise ChildrenUnsupported('fixture_native_owner_mismatch')
        if slot in self.anchors and self.anchors[slot]!=owner:raise ChildrenUnsupported('fixture_conflicting_anchor')
        self.anchors[slot]=owner
        self.command_id+=1;self.pending_commands+=1
        return bytes(self.mem[address+i] for i in range(size))

    def end(self):
        valid=all(bytes(self.mem[slot+i] for i in range(8))==struct.pack('<Q',owner) for slot,owner in self.anchors.items())
        packet=self.packet_id;self.packet_id=None;self.ends+=1;self.anchors={};self.command_id+=1
        return dict(packet_id=packet,validated=valid,pending=False,
            mapping_validation='packet_observed_pages_initial_ranges_and_end_v3',
            identity_and_file_verified_at_end=True,pid=1,creation_filetime='2',build_id=BUILD_ID,
            commands=self.pending_commands,first_command_id=packet+1,last_command_id=self.command_id-1,
            **{}) | self.end_patch


class Fixture:
    def __init__(self, *, description=True):
        self.session=OwnedSession();s=self.session
        self.context=ProductContext.current(BUILD_ID,'owned-only',1,s.game)
        self.skin=_NamedSkin(0x2000,0x1088)
        self.wrappers=(_RequiredWrapper('label',0x4000),)
        if description:self.wrappers+=(_RequiredWrapper('description',0x5000),)
        s.q(self.skin.owner_slot,self.skin.display)
        for d in (0x2000,0x4000,0x5000):
            s.q(d,s.module_base+VT['container']);s.q(d+0x38,0x1000 if d==0x2000 else 0x2000)
            s.put(d+0x6a,bytes.fromhex('00400050'))
        self.array(0x3000,[0x6000,0x4000,0x5000])
        self.cold=ModuleWatchReads(s,Limits(max_requests=12000,max_seconds=20))
        self.cold.phase='owned_cold'
        keys=list(_node_requests(0x2000,0x1088))
        keys += [(0x20d8,16,w.display+0x38,0x2000,0xe8) for w in self.wrappers]
        keys += [(0x3000,48,0x20d8,0x3000,48)]
        for w in self.wrappers: keys+=list(_node_requests(w.display,0x3000+(1 if w.role=='label' else 2)*16))
        for key in keys:self.cold.read(*key)
        end=s.end()
        result={'kind':'addressless_registered_ui_research','complete':True,'build_id':BUILD_ID,
            'product_eligible':False,'candidate_count':1,'packet_end':end,'request_count':self.cold.count,
            'game':s.game.copy(),'module_base':hex(s.module_base),'session_id':self.context.session_id}
        self.result=result
        self.fence=CurrentReadFence(self.cold,result)
        self.keys=tuple(keys)
        self.recipe=self.compile()
        self.now=0

    def compile(self, **kwargs):
        return _compile_owned_children(self.cold,result=self.result,fence=self.fence,context=self.context,
            skin=self.skin,wrappers=self.wrappers,known_keys=self.keys,**kwargs)

    def array(self,address,children):
        self.session.put(0x20d8,struct.pack('<2Q',address,len(children)))
        self.session.put(address,b''.join(struct.pack('<2Q',d,0xdead0000+i) for i,d in enumerate(children)))

    def fresh(self):
        self.session.calls=[];self.session.packet_id=10;self.session.command_id=10;self.session.pending_commands=0
        self.io=ModuleWatchReads(self.session,Limits(max_requests=12000,max_seconds=20))
        self.io.phase='owned_children_current'
        return self.io

    def read(self, **kwargs):
        return _read_current_children(self.recipe,self.io,context=self.context,_clock=lambda:self.now,**kwargs)

    def finish(self,pending, **kwargs):
        return _finish_children_packet(pending,self.io,context=self.context,**kwargs)


class ChildrenTests(unittest.TestCase):
    def test_relocation_index_and_nonrequired_sibling_changes_are_current_owned_relation(self):
        f=Fixture();f.array(0x7000,[0x5000,0x8000,0x9000,0x4000]);f.fresh()
        pending=f.read();self.assertFalse(pending.to_record()['complete'])
        first=f.session.calls.copy();self.assertEqual(first[13:],list(reversed(first[:13])))
        self.assertFalse(any(k[2] in (0x3010,0x3020) for k in first))
        result=f.finish(pending)
        self.assertTrue(result['complete']);self.assertEqual(result['owned_dependency_reads'],26)
        wrappers={w['role']:w for w in result['current_wrappers']}
        self.assertEqual(wrappers['label']['current_owner_slot'],'0x7030')
        self.assertEqual(wrappers['description']['current_owner_slot'],'0x7000')
        self.assertTrue(all(not result[k] for k in ('product_eligible','projection_binding_verified','current_observation_issued','sibling_semantics_verified')))
        self.assertIsNone(result['enabled']);self.assertIsNone(result['activation_available'])
        self.assertEqual(len(result['known_key_mapping']),12)
        # Every known old key is mapped; required-node fields keep the same exact bytes.
        old={tuple(r['old_request']):r for r in result['known_key_mapping']}
        self.assertEqual(set(old),set(f.keys))
        for key in f.keys:
            if old[key]['role'] in ('skin_fixed','member_fixed'):
                self.assertEqual(f.cold.saved[key],f.io.saved[tuple(old[key]['current_request'])])

    def test_same_array_and_indices_work_without_claiming_move(self):
        f=Fixture();f.fresh();result=f.finish(f.read())
        self.assertTrue(result['complete'])

    def test_label_only_is_supported_without_inventing_description(self):
        f=Fixture(description=False);f.array(0x7000,[0x4000]);f.fresh()
        result=f.finish(f.read())
        self.assertEqual([w['role'] for w in result['current_wrappers']],['label'])
        self.assertEqual(result['owned_dependency_reads'],18)

    def test_duplicate_missing_null_tagged_or_count257_fail_closed(self):
        for children in ([0x4000,0x4000,0x5000],[0x4000],[0,0x4000,0x5000],[0x6001,0x4000,0x5000],list(range(0x8000,0x8000+257*8,8)),[]):
            f=Fixture();f.array(0x7000,children);f.fresh()
            with self.subTest(children=children[:3]),self.assertRaises(ChildrenUnsupported):f.read()
            self.assertTrue(f.recipe._retired)
            self.assertEqual(f.session.ends,1)

    def test_wrong_current_skin_or_membership_owner_fails_native_owned_read(self):
        f=Fixture();f.fresh();f.session.q(0x1088,0xa000)
        with self.assertRaisesRegex(ChildrenUnsupported,'owner_mismatch'):f.read()

    def test_parent_visibility_type_and_uninterpreted_flags_changes_rejected(self):
        for address,raw in ((0x4038,struct.pack('<Q',0xa000)),(0x406a,b'\0\0\0\x50'),
                            (0x4000,struct.pack('<Q',0x10000000+VT['text'])),(0x406c,b'\1')):
            f=Fixture();f.fresh();f.session.put(address,raw)
            with self.subTest(address=address),self.assertRaises(ChildrenUnsupported):f.read()

    def test_array_change_after_forward_read_rejected_during_reverse(self):
        f=Fixture();f.array(0x7000,[0x4000,0x5000]);f.fresh()
        def change(n,key):
            if n==12:f.session.q(0x7008,123)
        f.session.before=change
        with self.assertRaisesRegex((ChildrenUnsupported,ValueError),'changed'):f.read()

    def test_header_change_during_member_reads_is_rejected_even_if_old_array_readable(self):
        f=Fixture();f.array(0x7000,[0x4000,0x5000]);f.fresh()
        def change(n,key):
            if n==6:f.session.q(0x20d8,0x9000)
        f.session.before=change
        with self.assertRaises(ChildrenUnsupported):f.read()

    def test_current_array_member_slot_is_rechecked_as_owner(self):
        f=Fixture();f.array(0x7000,[0x4000,0x5000]);f.fresh()
        def change(n,key):
            if n==6:f.session.q(0x7000,0x9000)
        f.session.before=change
        with self.assertRaisesRegex(ChildrenUnsupported,'owner_mismatch'):f.read()

    def test_packet_or_uncached_phase_swap_in_middle_fails(self):
        for what in ('packet','phase'):
            f=Fixture();f.fresh()
            def change(n,key):
                if n==2:
                    if what=='packet':f.session.packet_id=11
                    else:f.io.phase='discovery'
            f.session.before=change
            with self.subTest(what=what),self.assertRaises(ChildrenUnsupported):f.read()

    def test_read_budget_and_deadline_are_bounded_without_end_or_retry(self):
        for mode in ('reads','time'):
            f=Fixture();f.fresh()
            if mode=='time':f.session.before=lambda n,key:setattr(f,'now',4) if n==2 else None
            with self.subTest(mode=mode),self.assertRaises(ChildrenUnsupported):
                f.read(**({'max_reads':10} if mode=='reads' else {}))
            self.assertEqual(f.session.ends,1)

    def test_end_gate_validated_pending_mapping_identity_packet_fields_required(self):
        for patch in ({'validated':False},{'pending':True},{'mapping_validation':'old'},
                      {'identity_and_file_verified_at_end':False},{'packet_id':99},{'packet_id':True},
                      {'pid':99},{'pid':True},{'creation_filetime':'99'},{'build_id':'other'}):
            f=Fixture();f.fresh();pending=f.read();f.session.end_patch=patch
            with self.subTest(patch=patch),self.assertRaisesRegex(ChildrenUnsupported,'native_end_unverified'):f.finish(pending)
            self.assertTrue(f.recipe._retired)

    def test_missing_end_never_produces_complete_and_end_cannot_be_replayed(self):
        f=Fixture();f.fresh();pending=f.read()
        self.assertFalse(pending.to_record()['complete']);self.assertEqual(f.session.ends,1)
        f.finish(pending)
        with self.assertRaisesRegex(ChildrenUnsupported,'pending_or_age_invalid'):f.finish(pending)
        self.assertEqual(f.session.ends,2)

    def test_old_packet_or_externally_closed_packet_rejected_before_finish(self):
        for packet in (1,None,11):
            f=Fixture();f.fresh();pending=f.read();f.session.packet_id=packet
            with self.subTest(packet=packet),self.assertRaisesRegex(ChildrenUnsupported,'end_packet_changed'):f.finish(pending)

    def test_ttl_before_and_during_native_end_is_checked(self):
        for during in (False,True):
            f=Fixture();f.fresh();pending=f.read()
            if not during:f.now=1
            else:
                end=f.session.end
                def delayed_end():
                    value=end();f.now=1;return value
                f.session.end=delayed_end
            with self.subTest(during=during),self.assertRaisesRegex(ChildrenUnsupported,'receipt_expired'):f.finish(pending)
            self.assertEqual(f.session.ends,2 if during else 1)

    def test_exact_session_context_and_generation_retirement_required(self):
        f=Fixture();f.fresh()
        with self.assertRaises(ChildrenUnsupported):_read_current_children(f.recipe,f.io,context=replace(f.context,generation=2))
        f.recipe.retire()
        with self.assertRaises(ChildrenUnsupported):f.read()

    def test_saved_json_and_direct_constructor_have_no_recipe_authority(self):
        f=Fixture();archived=json.loads(json.dumps(f.recipe.to_record()))
        with self.assertRaises(ChildrenUnsupported):_compile_owned_children(archived,result=archived,fence=f.fence,context=f.context,
            skin=f.skin,wrappers=f.wrappers,known_keys=f.keys)
        with self.assertRaises(ChildrenUnsupported):_read_current_children(archived,f.fresh(),context=f.context)
        with self.assertRaises(ChildrenUnsupported):_ChildrenRecipe(None,session=f.session,context=f.context,
            skin=f.skin,wrappers=f.wrappers,roles=(),fixed=(),packet=1,fence=f.fence)
        with self.assertRaises(ChildrenUnsupported):_PendingChildren(None,None,None,None,None,None,None,None,None)

    def test_unclassified_and_missing_delegated_keys_are_explicit(self):
        f=Fixture();unknown=(0x4008,8,0x3010,0x4000,0xe8)
        with self.assertRaisesRegex(ChildrenUnsupported,'classification_incomplete') as caught:
            _compile_owned_children(f.cold,result=f.result,fence=f.fence,context=f.context,skin=f.skin,wrappers=f.wrappers,
                                    known_keys=f.keys[:-1]+(unknown,))
        self.assertEqual({r['reason'] for r in caught.exception.unclassified},{'unclassified','delegated_key_missing'})

    def test_cold_ledger_mutation_cannot_create_new_fixed_expectation(self):
        f=Fixture();key=f.keys[0];f.cold.saved[key]=bytes(8)
        with self.assertRaisesRegex(ChildrenUnsupported,'cold_ledger_changed'):f.compile()

    def test_invalid_cold_header_owner_or_absent_wrapper_has_no_recipe(self):
        for invalid in ('owner','missing'):
            f=Fixture()
            if invalid=='owner':skin=_NamedSkin(f.skin.display,0x9998)
            else:skin=f.skin
            wrappers=f.wrappers if invalid=='owner' else (_RequiredWrapper('label',0xa000),)
            with self.subTest(invalid=invalid),self.assertRaises(ChildrenUnsupported):
                _compile_owned_children(f.cold,result=f.result,fence=f.fence,context=f.context,skin=skin,wrappers=wrappers,known_keys=f.keys)

    def test_old_moved_membership_anchor_previously_registered_is_not_mixed(self):
        f=Fixture();f.array(0x7000,[0x5000,0x4000]);f.fresh()
        # It was still readable but belonged to the old array. Such a native
        # anchor must not be carried alongside the newly selected current slot.
        old=next(k for k in f.keys if k[2]==0x3010)
        f.io.read(*old)
        with self.assertRaisesRegex(ChildrenUnsupported,'old_membership_anchor_already_registered'):f.read()

    def test_cold_end_marker_packet_and_count_are_required(self):
        for patch in ({'mapping_validation':'v2'},{'packet_id':99},{'validated':False},{'identity_and_file_verified_at_end':False}):
            f=Fixture();f.result['packet_end'].update(patch)
            with self.subTest(patch=patch),self.assertRaisesRegex(ChildrenUnsupported,'cold_native_end_unverified'):f.compile()
        f=Fixture();f.result['request_count']+=1
        with self.assertRaisesRegex(ChildrenUnsupported,'actual_completed_cold_required'):f.compile()

    def test_defensive_diagnostics_do_not_change_private_recipe(self):
        f=Fixture();before=f.recipe.to_record();modified=f.recipe.to_record();modified['roles'].clear()
        self.assertEqual(f.recipe.to_record(),before)

    def test_parent_cold_fence_retirement_revokes_recipe(self):
        f=Fixture();f.fresh();f.fence.retire()
        with self.assertRaisesRegex(ChildrenUnsupported,'owner_changed_or_retired'):f.read()

    def test_identity_change_after_reads_prevents_end_call(self):
        f=Fixture();f.fresh();pending=f.read();f.session.game['creation']=3
        with self.assertRaisesRegex(ChildrenUnsupported,'owner_changed_or_retired'):f.finish(pending)
        self.assertEqual(f.session.ends,1)

    def test_native_end_retains_wrapper_parent_to_skin_and_new_membership_anchors(self):
        for slot,new_owner in ((0x4038,0xa000),(0x7030,0xa000)):
            f=Fixture();f.array(0x7000,[0x5000,0x8000,0x9000,0x4000]);f.fresh();pending=f.read()
            self.assertEqual(f.session.anchors[0x4038],0x2000)
            self.assertEqual(f.session.anchors[0x7030],0x4000)
            self.assertNotIn(0x3010,f.session.anchors)
            f.session.q(slot,new_owner)
            with self.subTest(slot=slot),self.assertRaisesRegex(ChildrenUnsupported,'native_end_unverified'):f.finish(pending)

    def test_late_same_io_old_membership_read_is_rejected_before_end(self):
        f=Fixture();f.array(0x7000,[0x5000,0x8000,0x9000,0x4000]);f.fresh();pending=f.read()
        f.io.read(0x4000,8,0x3010,0x4000,0xe8)
        with self.assertRaisesRegex(ChildrenUnsupported,'old_membership_anchor_already_registered'):f.finish(pending)
        self.assertEqual(f.session.ends,1)

    def test_other_io_or_direct_session_reads_before_helper_are_rejected(self):
        for direct in (False,True):
            f=Fixture();f.fresh()
            reader=f.session if direct else ModuleWatchReads(f.session,Limits(max_requests=12000,max_seconds=20))
            if not direct:reader.phase='outer'
            reader.read(0x4000,8,0x3010,0x4000,0xe8)
            with self.subTest(direct=direct),self.assertRaisesRegex(ChildrenUnsupported,'packet_io_accounting_disagrees'):f.read()

    def test_other_io_or_direct_session_reads_after_helper_are_rejected(self):
        for direct in (False,True):
            f=Fixture();f.fresh();pending=f.read()
            reader=f.session if direct else ModuleWatchReads(f.session,Limits(max_requests=12000,max_seconds=20))
            if not direct:reader.phase='outer'
            reader.read(*f.keys[0])
            with self.subTest(direct=direct),self.assertRaisesRegex(ChildrenUnsupported,'packet_io_accounting_disagrees'):f.finish(pending)
            self.assertEqual(f.session.ends,1)

    def test_same_io_unrelated_host_checks_before_and_after_helper_are_supported(self):
        f=Fixture();f.fresh();f.io.read(*f.keys[0]);pending=f.read();f.io.read(*f.keys[0])
        result=f.finish(pending)
        self.assertTrue(result['complete']);self.assertTrue(result['single_io_packet_accounting_verified'])
        self.assertEqual(result['native_end']['commands'],28)

    def test_prequeued_pipeline_at_entry_or_finish_is_rejected(self):
        for at_finish in (False,True):
            f=Fixture();f.fresh()
            pending=f.read() if at_finish else None
            f.session._pipelined=[]
            with self.subTest(at_finish=at_finish),self.assertRaisesRegex(ChildrenUnsupported,'packet_io_accounting_disagrees'):
                f.finish(pending) if at_finish else f.read()

    def test_old_anchor_added_inside_end_boundary_is_rejected_after_end(self):
        f=Fixture();f.array(0x7000,[0x5000,0x8000,0x9000,0x4000]);f.fresh();pending=f.read()
        original=f.session.end
        def end():
            f.io.read(0x4000,8,0x3010,0x4000,0xe8)
            return original()
        f.session.end=end
        with self.assertRaisesRegex(ChildrenUnsupported,'old_membership_anchor_already_registered'):f.finish(pending)

    def test_direct_read_inside_end_boundary_is_rejected_after_end(self):
        f=Fixture();f.fresh();pending=f.read();original=f.session.end
        def end():
            f.session.read(*f.keys[0])
            return original()
        f.session.end=end
        with self.assertRaisesRegex(ChildrenUnsupported,'packet_io_accounting_disagrees'):f.finish(pending)

    def test_native_end_command_receipt_must_match_single_io_accounting(self):
        for patch in ({'commands':99},{'first_command_id':99},{'last_command_id':99}):
            f=Fixture();f.fresh();pending=f.read();f.session.end_patch=patch
            with self.subTest(patch=patch),self.assertRaisesRegex(ChildrenUnsupported,'native_end_unverified'):f.finish(pending)


if __name__=='__main__':unittest.main()
