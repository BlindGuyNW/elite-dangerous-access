"""Portable pure projection tests; no closed files, collector or game required."""
import json,unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
from native.fixtures.current_selected_projection_test_fixture import projection_fixture as fixture,program_for,observe
from native.current_focus_projection_fresh import (compile_selected_projection,refresh_selected_projection,
    ProjectionFreshUnsupported,_SelectedProjectionProgram,_FreshReceipt,_ISSUER)
from native.current_focus_children_refresh import refresh_focus_children,FocusChildrenResult
from native.fixtures.current_focus_children_test_fixture import move
from native.current_menu_content import _digest
from elite_access.observation_context import FenceReadback,ContextIdentity,ReviewedSource,ObservationContext

class FreshTests(unittest.TestCase):
    def setUp(self):
        self.s,self.c,self.r,self.p=fixture();self.stopped=False;self.gates=[];self.calls=[]
        self.timer=patch('time.monotonic',side_effect=lambda:self.s.now);self.timer.start();self.addCleanup(self.timer.stop)
    def gate(self,stage):self.gates.append(stage);return True
    def refresh(self,**kw):
        def callback(prepared,binding):
            readback=None # No request completion in ordinary research fixtures.
            self.calls.append((prepared,binding,readback));return readback
        return refresh_selected_projection(self.p,self.s,self.c,source_gate=kw.pop('source_gate',self.gate),
            host_gate=kw.pop('host_gate',self.gate),stop=kw.pop('stop',lambda:self.stopped),
            on_prepared=kw.pop('on_prepared',callback),clock=lambda:self.s.now,**kw)
    def rejected(self,reason,**kw):
        with self.assertRaisesRegex(ProjectionFreshUnsupported,reason) as caught:self.refresh(**kw)
        self.assertTrue(self.p._retired);self.assertTrue(self.r._fence.retired)
        return caught.exception
    def observe(self,verifier):
        channel=object()
        owner=ObservationContext(ContextIdentity('a'*64,'synthetic','unit'),ReviewedSource('synthetic','b'*64,'c'*64,'unit'),
            channel=channel,verify_fence=verifier,ttl_ns=1_500_000_000,max_fence_span_ns=1_500_000_000,
            clock_ns=lambda:int(self.s.now*1_000_000_000))
        result=owner.validate(owner.begin_observation(channel=channel),channel=channel)
        return result,owner

    def test_moved_focus_and_arrays_build_new_pair_from_one_actual_endpoint(self):
        move(self.s,self.r);ends=self.s.ends;ticket=self.refresh();pair=ticket.take()
        self.assertEqual(self.s.ends,ends+1);self.assertEqual(pair.prepared.content.label,'F2')
        self.assertEqual((pair.prepared.content.position,pair.prepared.content.count),(3,5))
        self.assertIs(pair.prepared,self.calls[0][0]);self.assertIs(pair.binding,self.calls[0][1]);self.assertIs(pair.readback,self.calls[0][2])
        ref=pair.binding.named.current
        self.assertIs(ref,pair.binding.scope.current);self.assertIs(ref,pair.binding.conditional.current)
        self.assertEqual((ref.as3,ref.traits,ref.display),(self.r._base_recipe._roster[2]['as3'],self.r._base_recipe._roster[2]['traits'],self.r._base_recipe._roster[2]['display']))
        self.assertEqual(pair.prepared.binding_fingerprint,_digest(json.loads(self.p._descriptor._rows[2]._binding_json)))
        for name in ('selected','enabled','visible'):self.assertIsNone(getattr(pair.prepared.content,name))
        self.assertFalse(pair.binding.to_record()['current_projection_supported']);self.assertFalse(pair.prepared.product_eligible)
        self.assertEqual(self.gates,['before','before','after','after','take','take'])

    def test_unchanged_selected_projection_matches_existing_schema(self):
        old=self.p._descriptor._cold_prepared;pair=self.refresh().take()
        self.assertEqual(pair.prepared,old);self.assertIsNot(pair.prepared,old)

    def test_ticket_one_shot_and_saved_record_never_reenters(self):
        ticket=self.refresh();record=json.loads(json.dumps(ticket.to_record()));ticket.take()
        with self.assertRaisesRegex(ProjectionFreshUnsupported,'ticket_consumed'):ticket.take()
        for fake in (record,FocusChildrenResult(True,None,'{}'),self.r,SimpleNamespace(_original=self.r)):
            with self.assertRaisesRegex(ProjectionFreshUnsupported,'private_program_required'):
                refresh_selected_projection(fake,self.s,self.c,source_gate=self.gate,host_gate=self.gate,stop=lambda:False)

    def test_public_constructor_cannot_issue_private_receipt(self):
        with self.assertRaisesRegex(ProjectionFreshUnsupported,'private_receipt_issuer'):
            _FreshReceipt(object(),None,None,None,None,None,None,None)
        with self.assertRaisesRegex(ProjectionFreshUnsupported,'private_program_issuer'):
            _SelectedProjectionProgram(object(),self.p._descriptor,self.c,{}, {})

    def test_wrong_context_or_session_rejected_before_begin(self):
        for field in ('context','session'):
            self.s,self.c,self.r,self.p=fixture();ends=self.s.ends
            with self.subTest(field=field),self.assertRaises(Exception):
                refresh_selected_projection(self.p,object() if field=='session' else self.s,
                    replace(self.c) if field=='context' else self.c,source_gate=self.gate,host_gate=self.gate,stop=lambda:False)
            self.assertTrue(self.r._retired);self.assertEqual(self.s.ends,ends)

    def test_stop_before_read_or_during_read_retires_and_no_callback(self):
        self.stopped=True;self.rejected('stopped');self.assertFalse(self.calls)
        self.s,self.c,self.r,self.p=fixture();self.stopped=False;ends=self.s.ends
        self.s.hook=lambda:setattr(self,'stopped',True)
        error=self.rejected('executor_incomplete');self.assertIn('stopped',error.record['error']['message'])
        self.assertEqual(self.s.ends,ends);self.assertFalse(self.calls)
        self.assertTrue(error.record['collector_cleanup_required'])

    def test_callback_exception_preserved_and_no_ticket_after_real_end(self):
        def callback(*_):raise ValueError('owned_callback_failed')
        ends=self.s.ends;e=self.rejected('executor_incomplete',on_prepared=callback)
        self.assertEqual(self.s.ends,ends+1);self.assertEqual(e.record['error']['phase'],'selected_projection_callback')
        self.assertEqual(e.record['error']['message'],'owned_callback_failed')

    def test_callback_stop_or_native_deadline_prevents_staging(self):
        for mode in ('stop','clock'):
            self.s,self.c,self.r,self.p=fixture();self.stopped=False
            def callback(*_):
                if mode=='stop':self.stopped=True
                else:self.s.now=1.0
                return object()
            with self.subTest(mode=mode):self.rejected('executor_incomplete',on_prepared=callback)

    def test_request_before_gate_budget_unchanged(self):
        def slow(stage):self.s.now=1.5;return True
        ends=self.s.ends;self.rejected('request_deadline',source_gate=slow)
        self.assertEqual(self.s.ends,ends);self.assertFalse(self.calls)

    def test_initial_source_validation_is_inside_request_span(self):
        original=self.p._require_owner;first=True;ends=self.s.ends
        def owner(session,context):
            nonlocal first
            if first:first=False;self.s.now=1.5
            return original(session,context)
        self.p._require_owner=owner
        self.rejected('request_deadline')
        self.assertEqual(self.s.ends,ends);self.assertFalse(self.calls)

    def test_after_gate_failure_discards_callback_pair(self):
        def host(stage):return stage!='after'
        self.rejected('host_gate_after',host_gate=host);self.assertEqual(len(self.calls),1)

    def test_after_gate_time_and_take_age_retirement_stop_all_fail_closed(self):
        for mode in ('after_age','take_age','retire','stop','source'):
            self.s,self.c,self.r,self.p=fixture();self.stopped=False
            def host(stage):
                if mode=='after_age' and stage=='after':self.s.now=.75
                return True
            if mode=='after_age':
                self.rejected('receipt_expired',host_gate=host);continue
            ticket=self.refresh()
            if mode=='take_age':self.s.now=.75
            elif mode=='retire':self.r._fence.retire()
            elif mode=='stop':self.stopped=True
            elif mode=='source':self.r._io.count+=1
            with self.subTest(mode=mode),self.assertRaises(Exception):ticket.take()
            self.assertTrue(self.p._retired);self.assertIsNone(ticket._attempt.pair)

    def test_bad_end_fixed_change_and_text_change_never_call_builder(self):
        for mode in ('end','fixed','text'):
            self.s,self.c,self.r,self.p=fixture();self.calls=[]
            if mode=='end':self.s.bad_end=True
            elif mode=='fixed':self.s.write(0x30110,b'X')
            else:
                f=self.r._base_recipe._text_refresh.fields[0];self.s.write(f.paragraphs[0].baseline_buffer,b'X')
            with self.subTest(mode=mode):self.rejected('executor_incomplete')
            self.assertFalse(self.calls)

    def test_callback_cannot_mix_another_packet_after_end(self):
        def callback(*_):self.s.begin(1,750);return object()
        self.rejected('executor_incomplete',on_prepared=callback)

    def test_real_wire_decoder_pipeline_still_supplies_one_endpoint(self):
        from native.fixtures.current_focus_children_wire_test_fixture import fixture as wire_fixture
        self.s,self.c,self.r,peer=wire_fixture(extra_fixed=24)
        self.p=program_for(self.c,self.r);move(self.s,self.r)
        self.s.now=0.0
        with patch('subprocess.Popen',side_effect=AssertionError('process_forbidden')):
            pair=self.refresh().take()
        self.assertEqual(peer.ends,1);self.assertEqual(pair.prepared.content.label,'F2')
        self.assertTrue(any(len(group)>1 for group in peer.writes))

    def test_nonboolean_host_stop_contract_and_unbound_readback_reject(self):
        self.rejected('stopped_or_stop_contract',stop=lambda:None)
        self.s,self.c,self.r,self.p=fixture()
        def callback(prepared,binding):
            return FenceReadback(prepared.content,prepared.context_fingerprint,prepared.binding_fingerprint,None,None,0,None)
        e=self.rejected('executor_incomplete',on_prepared=callback)
        self.assertIn('bound_current_request_required',e.record['error']['message'])

    def test_failed_after_gate_or_artifact_exception_never_leaves_source_fence_usable(self):
        def gate(stage):
            if stage=='after':raise OSError('owned_artifact_write_failed')
            return True
        with self.assertRaisesRegex(OSError,'owned_artifact_write_failed'):self.refresh(source_gate=gate)
        self.assertTrue(self.r._fence.retired);self.assertTrue(self.r._retired)

    def test_completed_receipt_cannot_cross_owner_thread(self):
        import threading
        ticket=self.refresh();errors=[]
        def consume():
            try:ticket.take()
            except Exception as error:errors.append(error)
        thread=threading.Thread(target=consume);thread.start();thread.join()
        self.assertEqual(len(errors),1);self.assertIn('request_deadline_or_owner',str(errors[0]))
        self.assertTrue(self.r._fence.retired)

    def test_endpoint_receipt_is_consumed_and_bound_to_exact_io_and_nonce(self):
        ticket=self.refresh();a=ticket._attempt
        self.assertTrue(a.receipt.consumed);self.assertIs(a.receipt.io,a.io);self.assertIs(a.receipt.end,a.end)
        self.assertIsNot(a.io,self.r._io)
        with self.assertRaisesRegex(ProjectionFreshUnsupported,'receipt_consumed'):a.receipt.consume(a)
        ticket.retire();self.assertTrue(self.p._retired)

    def test_callback_scope_is_not_an_authority_even_if_frozen_dataclass_copied(self):
        pair=self.refresh().take();copy=replace(pair.binding)
        with self.assertRaisesRegex(ProjectionFreshUnsupported,'private_cold_descriptor_required'):
            compile_selected_projection(copy,{},context=self.c)

    def test_callback_old_prepared_copied_content_or_wrong_fingerprint_rejected(self):
        for mode in ('old','copied','fingerprint','json'):
            self.s,self.c,self.r,self.p=fixture();move(self.s,self.r)
            errors=[]
            def verifier(request):
                def callback(prepared,binding):
                    old=self.p._descriptor._cold_prepared
                    content=old.content if mode=='old' else replace(prepared.content) if mode=='copied' else prepared.content
                    if mode=='json':return {'content':prepared.to_record()}
                    return request.complete(content,context_fingerprint=prepared.context_fingerprint,
                        binding_fingerprint=old.binding_fingerprint if mode=='fingerprint' else prepared.binding_fingerprint)
                errors.append(self.rejected('executor_incomplete',request=request,on_prepared=callback))
                raise RuntimeError('owned_fixture_rejected')
            with self.subTest(mode=mode):
                result,_=self.observe(verifier)
                self.assertFalse(result.accepted);self.assertEqual(len(errors),1)
                self.assertIn('callback_readback_not_same_prepared',errors[0].record['error']['message'])

    def test_exact_active_request_and_same_prepared_returned_once(self):
        pairs=[];move(self.s,self.r)
        def verifier(request):
            def callback(prepared,binding):
                return request.complete(prepared.content,context_fingerprint=prepared.context_fingerprint,
                    binding_fingerprint=prepared.binding_fingerprint)
            pair=self.refresh(request=request,on_prepared=callback).take();pairs.append(pair)
            self.assertIs(pair.readback._request,request);self.assertIs(pair.readback,request._readback)
            return pair.readback
        result,_=self.observe(verifier)
        self.assertTrue(result.accepted,result);self.assertIs(result.current.content,pairs[0].prepared.content)

    def test_other_active_request_same_content_cannot_replace_bound_request(self):
        errors=[]
        def verifier(request):
            def callback(prepared,binding):
                other=[]
                def other_verifier(req):
                    rb=req.complete(prepared.content,context_fingerprint=prepared.context_fingerprint,
                        binding_fingerprint=prepared.binding_fingerprint);other.append(rb);return rb
                result,_=self.observe(other_verifier);self.assertTrue(result.accepted)
                return other[0]
            errors.append(self.rejected('executor_incomplete',request=request,on_prepared=callback))
            raise RuntimeError('owned_fixture_rejected')
        result,_=self.observe(verifier)
        self.assertFalse(result.accepted);self.assertEqual(len(errors),1)
        self.assertIn('callback_readback_not_current_request',errors[0].record['error']['message'])

    def test_request_invalidated_after_completion_does_not_leave_prepared_ticket(self):
        errors=[]
        def verifier(request):
            def callback(prepared,binding):
                rb=request.complete(prepared.content,context_fingerprint=prepared.context_fingerprint,
                    binding_fingerprint=prepared.binding_fingerprint)
                object.__setattr__(request,'_open',False) # Owned fixture invalidation.
                return rb
            errors.append(self.rejected('executor_incomplete',request=request,on_prepared=callback))
            raise RuntimeError('owned_fixture_rejected')
        result,_=self.observe(verifier)
        self.assertFalse(result.accepted);self.assertIn('current_request_changed',errors[0].record['error']['message'])

    def test_projection_optin_preserves_no_optin_native_program_and_false_flags(self):
        self.s,self.c,self.r,self.p=fixture();move(self.s,self.r);self.s.calls=[]
        expected=refresh_focus_children(self.r,self.s,self.c,clock=lambda:self.s.now)
        calls=list(self.s.calls)
        self.s,self.c,self.r,self.p=fixture();move(self.s,self.r);self.s.calls=[]
        ticket=self.refresh();pair=ticket.take()
        self.assertTrue(expected.complete,expected.to_record())
        self.assertEqual(calls,self.s.calls)
        self.assertEqual(expected.to_record()['request_count'],ticket._attempt.io.count)
        self.assertEqual(pair.binding.named.current.as3,expected.focus.as3)
        self.assertFalse(expected.to_record()['projection_binding_verified'])
        self.assertFalse(pair.prepared.product_eligible)

