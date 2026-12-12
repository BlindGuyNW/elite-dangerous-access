"""Invented combined cold/fresh fixture; never a merged historical packet."""
from dataclasses import replace
import json
import struct
import unittest
from unittest.mock import patch
from native.current_children_recipe import (_read_current_children,_finish_children_packets,
    _finish_children_packet,ChildrenUnsupported)
from native.module_watch import ModuleWatchReads
from native.current_menu_probe import Limits
from native.current_focus_children_refresh import refresh_focus_children
from native.fixtures.current_focus_children_test_fixture import whole_fixture,move

class GroupTests(unittest.TestCase):
    def setUp(self):
        self.s,self.c,self.r=whole_fixture();move(self.s,self.r)
        self.s.begin(12000,750);self.io=ModuleWatchReads(self.s,Limits(max_requests=12000,max_seconds=3))
        self.io.phase='group';self.ps=tuple(_read_current_children(p.recipe,self.io,context=self.c,_clock=lambda:self.s.now)
            for p in self.r._children[:2]);self.ends=self.s.ends
    def finish(self,ps=None,**kw):return _finish_children_packets(self.ps if ps is None else ps,self.io,context=kw.pop('context',self.c),**kw)
    def test_group_one_end_shared_receipt_every_child(self):
        result=self.finish();self.assertEqual(self.s.ends,self.ends+1)
        self.assertEqual(len(result['children']),2)
        self.assertTrue(all(p.consumed for p in self.ps))
        self.assertTrue(all(c['native_end']==result['native_end'] for c in result['children']))
    def test_duplicate_preflight_does_not_consume_or_retire(self):
        with self.assertRaises(ChildrenUnsupported):self.finish((self.ps[0],self.ps[0]))
        self.assertTrue(all(not p.consumed and not p.recipe._retired for p in self.ps));self.assertEqual(self.s.ends,self.ends)
    def test_consumed_or_wrong_io_preflight_preserves_other_valid_recipe(self):
        self.ps[0].consumed=True
        with self.assertRaises(ChildrenUnsupported):self.finish()
        self.assertFalse(self.ps[1].consumed);self.assertFalse(self.ps[1].recipe._retired)
        self.ps[0].consumed=False
        with self.assertRaises(ChildrenUnsupported):_finish_children_packets(self.ps,object(),context=self.c)
        self.assertTrue(all(not p.consumed for p in self.ps))
    def test_wrong_context_after_preflight_consumes_retires_all(self):
        with self.assertRaises(ChildrenUnsupported):self.finish(context=replace(self.c))
        self.assertTrue(all(p.consumed and p.recipe._retired for p in self.ps));self.assertEqual(self.s.ends,self.ends)
    def test_wrong_packet_after_preflight_consumes_retires_all(self):
        self.ps[1].packet+=1
        with self.assertRaisesRegex(ChildrenUnsupported,'group_packet_disagrees'):self.finish()
        self.assertTrue(all(p.consumed and p.recipe._retired for p in self.ps));self.assertEqual(self.s.ends,self.ends)
    def test_one_child_old_anchor_pollutes_global_io_and_rejects_all(self):
        old=next(r.old_request for r in self.ps[0].recipe._roles if r.role=='member_fixed')
        self.io.read(*old) # Old array still allocated; native owner equality alone can pass.
        with self.assertRaisesRegex(ChildrenUnsupported,'old_membership_anchor'):self.finish()
        self.assertTrue(all(p.consumed and p.recipe._retired for p in self.ps))
    def test_late_clock_or_source_after_real_end_retires_every_child(self):
        def clock():return 1.0 if self.s.ends>self.ends else 0.0
        self.ps[1].clock=clock
        with self.assertRaisesRegex(ChildrenUnsupported,'receipt_expired'):self.finish()
        self.assertEqual(self.s.ends,self.ends+1);self.assertTrue(all(p.recipe._retired for p in self.ps))
    def test_source_retires_after_end_without_end_dictionary_injection(self):
        def clock():
            if self.s.ends>self.ends:self.r._fence.retire()
            return 0.0
        self.ps[1].clock=clock
        with self.assertRaisesRegex(ChildrenUnsupported,'retired'):self.finish()
        self.assertEqual(self.s.ends,self.ends+1);self.assertTrue(all(p.recipe._retired for p in self.ps))
    def test_retired_source_before_end_consumes_retires_group(self):
        self.r._fence.retire()
        with self.assertRaises(ChildrenUnsupported):self.finish()
        self.assertTrue(all(p.consumed and p.recipe._retired for p in self.ps));self.assertEqual(self.s.ends,self.ends)
    def test_invalid_real_end_receipt_retires_entire_group(self):
        self.s.bad_end=True
        with self.assertRaisesRegex(ChildrenUnsupported,'native_end_unverified'):self.finish()
        self.assertEqual(self.s.ends,self.ends+1);self.assertTrue(all(p.consumed and p.recipe._retired for p in self.ps))
    def test_single_wrapper_has_original_shape_no_group_fields(self):
        result=_finish_children_packet(self.ps[0],self.io,context=self.c)
        self.assertEqual(result['kind'],'current_owned_named_skin_children_research')
        self.assertNotIn('children',result);self.assertNotIn('all_pending_consumed',result)


class WholeTests(unittest.TestCase):
    def setUp(self):
        self.timer=patch('time.monotonic',side_effect=lambda:self.s.now)
        self.s,self.c,self.r=whole_fixture();self.timer.start();self.addCleanup(self.timer.stop)
    def run_refresh(self):
        def emit(event):self.s.phase=event.get('phase',self.s.phase)
        return refresh_focus_children(self.r,self.s,self.c,emit=emit,clock=lambda:self.s.now)
    def bad(self,reason):
        result=self.run_refresh();d=result.to_record()
        self.assertFalse(result.complete,d);self.assertIsNone(result.focus);self.assertIn(reason,d['error']['message'])
        self.assertTrue(self.r._retired);self.assertTrue(all(p.recipe._retired for p in self.r._children))
        return d
    def test_changed_focus_and_all_five_arrays_in_one_io_one_end(self):
        move(self.s,self.r);ends=self.s.ends;result=self.run_refresh();d=result.to_record()
        self.assertTrue(result.complete,d);self.assertEqual(result.focus.index_zero_based,2)
        self.assertEqual(self.s.ends,ends+1);self.assertEqual(len(d['children_group']['children']),5)
        self.assertEqual(d['request_count'],d['expected_request_count'])
        self.assertEqual(d['request_count'],self.s.pending_commands)
        self.assertEqual(d['original_text_field_count'],10)
        self.assertFalse(d['projection_binding_verified']);self.assertFalse(d['normal_focus_transition_supported'])
        self.__class__.success=d
    def test_fixed_padding_and_source_metadata_still_fail(self):
        for address in (0x30110,0x60000):
            with self.subTest(address=address):
                self.s,self.c,self.r=whole_fixture();move(self.s,self.r)
                self.s.write(address,bytes([self.s.memory[address]^1]));self.bad('fixed_dependency_changed')
    def dispatch_fixture(self, *, enroll=True, merge_record=False):
        owner, slot = 0x300000, 0x130000
        key = owner + 4, 0x4c, slot, owner, 0x50
        expected = b'D' * 0x44 + bytes(8)
        record = ('read', key, expected, len(expected)) if enroll else None
        entries = ((key, expected),)
        if merge_record:
            entries += (((owner, 4, slot, owner, 0x50), b'HEAD'),)
        with patch('native.current_read_fence.compile_dispatch_record', return_value=record):
            self.s, self.c, self.r = whole_fixture(fixed_entries=entries)
        move(self.s, self.r)
        return key

    def test_owned_dispatch_allows_reader_count_changes_and_requires_late_read(self):
        key = self.dispatch_fixture(enroll=False)
        control = self.run_refresh().to_record()
        self.assertTrue(control['complete'], control)
        self.assertNotIn('registered_dispatch_record_rechecked', control)

        key = self.dispatch_fixture()
        count_address = key[0] + key[1] - 4
        self.s.write(count_address, struct.pack('<I', 1))
        def change_reader_count():
            if self.s.phase == 'late_registered_dispatch':
                self.s.write(count_address, struct.pack('<I', 2))
        self.s.hook = change_reader_count
        self.s.calls.clear()
        ends = self.s.ends
        result = self.run_refresh().to_record()

        self.assertTrue(result['complete'], result)
        self.assertTrue(result['registered_dispatch_record_rechecked'])
        self.assertNotIn('all_remaining_fixed_bytes_equal', result)
        self.assertEqual([phase for phase, kind, args in self.s.calls if kind == 'read' and args == key],
                         ['remaining_fixed_and_focus', 'late_registered_dispatch'])
        self.assertEqual(result['checked_bytes'], control['checked_bytes'] + key[1])
        self.assertEqual(result['expected_request_count'], control['expected_request_count'] + 1)
        self.assertEqual(result['request_count'], result['children_group']['native_end']['commands'])
        self.assertEqual(self.s.ends, ends + 1)

    def test_dispatch_change_needs_enrollment_and_structural_bytes_still_match(self):
        for enroll, offset, raw in (
                (False, 0x48, struct.pack('<I', 1)),
                (True, 0x00, b'X'),
                (True, 0x44, struct.pack('<I', 1)),
                (True, 0x48, struct.pack('<I', 0x10000000))):
            with self.subTest(enroll=enroll, offset=offset, raw=raw):
                key = self.dispatch_fixture(enroll=enroll)
                self.s.write(key[0] + offset, raw)
                ends = self.s.ends
                result = self.bad('fixed_dependency_changed')
                self.assertEqual(self.s.ends, ends)
                self.assertNotIn('single_actual_native_end', result)
                self.assertNotIn('registered_dispatch_record_rechecked', result)

    def test_dispatch_enrollment_cannot_relax_a_merged_fixed_read(self):
        key = self.dispatch_fixture(merge_record=True)
        self.s.write(key[0] + 0x48, struct.pack('<I', 1))
        ends = self.s.ends
        self.bad('fixed_dependency_changed')
        self.assertEqual(self.s.ends, ends)

    def test_late_dispatch_structural_or_writer_change_prevents_end(self):
        for offset, raw in ((0, b'X'), (0x48, struct.pack('<I', 0x80000000))):
            with self.subTest(offset=offset):
                key = self.dispatch_fixture()
                def change_late():
                    if self.s.phase == 'late_registered_dispatch':
                        self.s.write(key[0] + offset, raw)
                self.s.hook = change_late
                ends = self.s.ends
                result = self.bad('late_registered_dispatch_changed')
                self.assertEqual(self.s.ends, ends)
                self.assertNotIn('single_actual_native_end', result)
                self.assertNotIn('registered_dispatch_record_rechecked', result)

    def test_late_dispatch_read_still_uses_the_original_owner(self):
        key = self.dispatch_fixture()
        def change_owner():
            if self.s.phase == 'late_registered_dispatch':
                self.s.q(key[2], key[3] + 8)
        self.s.hook = change_owner
        ends = self.s.ends
        result = self.bad('owner')
        self.assertNotIn('single_actual_native_end', result)
        self.assertEqual(self.s.ends, ends)

    def test_invalid_focus_does_not_complete_children_group(self):
        move(self.s,self.r);self.s.write(0x40100,struct.pack('<i',-1));ends=self.s.ends
        self.bad('focus_index_onehot_disagrees');self.assertEqual(self.s.ends,ends)
    def test_missing_member_type_parent_flags_or_duplicate_child(self):
        for case in ('missing','type','parent','flags','duplicate'):
            with self.subTest(case=case):
                self.s,self.c,self.r=whole_fixture();move(self.s,self.r)
                p=self.r._children[0];w=p.recipe._wrappers[0];array=0x180000
                if case=='missing':self.s.q(array+48,0x166000)
                if case=='type':self.s.q(w.display,0xface0)
                if case=='parent':self.s.q(w.display+0x38,0xface0)
                if case=='flags':self.s.write(w.display+0x6a,b'\0'*4)
                if case=='duplicate':self.s.q(array+48,p.recipe._wrappers[1].display)
                self.bad('')
    def test_new_array_aliases_fixed_focus_or_other_fresh_array(self):
        for target in (0x30100,0x60000,0x180000):
            with self.subTest(target=target):
                self.s,self.c,self.r=whole_fixture();move(self.s,self.r)
                i=1 if target==0x180000 else 0
                self.s.write(self.r._children[i].recipe._skin.display+0xd8,struct.pack('<QQ',target,4))
                self.bad('fresh_children_array_alias')
    def test_text_buffer_cannot_alias_new_current_children_array(self):
        move(self.s,self.r);self.s.q(0x90200,0x180000);self.bad('fresh_array_alias_with_other_read')
    def test_nonselected_label_and_description_text_values_remain_required(self):
        for address in (0x90300,0x114300):
            with self.subTest(address=address):
                self.s,self.c,self.r=whole_fixture();move(self.s,self.r)
                self.s.write(address,b'Z\0');self.bad('body_content_changed')
    def test_selected_identity_changed_after_fixed_reads_is_rejected(self):
        move(self.s,self.r)
        def hook():
            if self.s.phase=='selected_binding':self.s.q(0x12028,0xface0)
        self.s.hook=hook;self.bad('')
    def test_mid_read_focus_or_array_change_retires_all(self):
        for phase in ('final_focus','final_children:0'):
            with self.subTest(phase=phase):
                self.s,self.c,self.r=whole_fixture();move(self.s,self.r)
                def hook():
                    if self.s.phase==phase:
                        if phase=='final_focus':self.s.q(0x30100,0xdead0)
                        else:self.s.write(0x180000+8,b'X')
                self.s.hook=hook;self.bad('')
    def test_source_count_mismatch_and_context_copy_rejected_before_begin(self):
        self.r._io.count+=1;ends=self.s.ends;self.bad('source_io_count_changed');self.assertEqual(self.s.ends,ends)
        self.s,self.c,self.r=whole_fixture();self.c=replace(self.c);self.bad('source_fence_context')
    def test_same_io_accounting_detects_direct_session_read(self):
        move(self.s,self.r);fired=False
        def hook():
            nonlocal fired
            if not fired:
                fired=True;self.s.pending_commands+=1;self.s.command_id+=1
        self.s.hook=hook;self.bad('packet_io_accounting_disagrees')
    def test_whole_deadline_and_native_end_failure(self):
        move(self.s,self.r)
        self.s.hook=lambda:setattr(self.s,'now',1.0)
        self.bad('deadline')
        self.s,self.c,self.r=whole_fixture();move(self.s,self.r);self.s.bad_end=True;self.bad('native_end_unverified')
    def test_retired_whole_recipe_never_reopens_or_revives(self):
        self.r.retire();count=self.s.command_id;self.bad('retirement_changed');self.assertEqual(self.s.command_id,count)
