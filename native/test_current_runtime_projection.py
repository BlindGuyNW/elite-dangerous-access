"""Portable invented same-packet runtime/projection tests."""
from dataclasses import replace,FrozenInstanceError
import json,struct,subprocess,unittest
from unittest.mock import patch
from types import SimpleNamespace
from native.fixtures.current_selected_projection_test_fixture import runtime_fixture as combined_fixture,new_string,observe
from native.current_runtime_projection import (_RuntimeSelectedProjectionProgram,_CurrentRuntimeProof,
    _ISSUER,_require_runtime_proof,_check_runtime_program,compile_runtime_selected_projection,
    refresh_runtime_selected_projection)
from native.current_focus_projection_fresh import (ProjectionFreshUnsupported,refresh_selected_projection,
    compile_selected_projection,_ProjectionAttempt)
from native.current_focus_runtime_dependencies import refresh_runtime_dependencies,LOCK_RVA
from native.fixtures.current_focus_children_test_fixture import move
from native.current_focus_children_refresh import refresh_focus_children,FocusChildrenResult

class CombinedTests(unittest.TestCase):
    def setUp(self):
        self.s,self.c,self.cap,self.peer,self.p=combined_fixture();self.stopped=False;self.calls=[]
        self.timer=patch('time.monotonic',side_effect=lambda:self.s.now);self.timer.start();self.addCleanup(self.timer.stop)
        self.no_process=patch('subprocess.Popen',side_effect=AssertionError('process_forbidden'));self.no_process.start();self.addCleanup(self.no_process.stop)
    def refresh(self,**kw):
        def callback(prepared,binding):self.calls.append((prepared,binding));return None
        return refresh_runtime_selected_projection(self.p,self.s,self.c,source_gate=kw.pop('source_gate',lambda stage:True),
            host_gate=kw.pop('host_gate',lambda stage:True),stop=kw.pop('stop',lambda:self.stopped),
            on_prepared=kw.pop('on_prepared',callback),clock=lambda:self.s.now,**kw)
    def rejected(self,reason='executor_incomplete',**kw):
        with self.assertRaisesRegex(Exception,reason) as caught:self.refresh(**kw)
        self.assertTrue(self.p._retired);self.assertTrue(self.cap._original._retired);self.assertTrue(self.cap._original._fence.retired)
        return caught.exception

    def test_moved_focus_changed_string_reader_lock_share_one_receipt_io_end(self):
        move(self.s,self.cap._original);node,chars=new_string(self.peer,self.cap)
        self.peer.put(self.s.module_base+LOCK_RVA,struct.pack('<2I',7,0))
        ticket=self.refresh();a=ticket._attempt;proof=a._runtime_proof;pair=ticket.take()
        self.assertEqual(self.peer.ends,1);self.assertEqual(pair.prepared.content.label,'F2')
        self.assertIs(proof,a.receipt.runtime_proof);self.assertIs(proof,pair.binding._runtime_validation)
        self.assertIs(proof._original,self.cap._original);self.assertIs(proof._runtime,self.cap)
        self.assertIs(proof._io,a.io);self.assertIs(proof._end,a.end);self.assertIs(proof._nonce,a.nonce)
        self.assertEqual(proof._packet,a.end['packet_id']);self.assertEqual(proof._text,'button')
        self.assertEqual(proof._node_key[0],node);self.assertEqual(proof._chars_key[0],chars)
        record=pair.binding.to_record()['runtime_validation']
        self.assertEqual(record['registry_fast_lock_raw'],7);self.assertEqual(record['utf8_bytes_hex'],b'button'.hex())
        for name in ('input_method_semantic_mapping_verified','original_property_dispatch_verified',
            'current_projection_supported','product_eligible','lease_issued','changes_prepared_semantic_fingerprint'):
            self.assertFalse(record[name])
        self.assertIsNone(pair.prepared.content.enabled);self.assertIsNone(pair.prepared.content.selected)
        with self.assertRaises(FrozenInstanceError):proof._text='changed'
        archive=proof.to_record();archive['input_method_utf8']='invented';self.assertEqual(proof.to_record()['input_method_utf8'],'button')

    def test_strings_and_locks_do_not_change_prepared_semantic_fingerprint(self):
        first=self.refresh().take();self.s,self.c,self.cap,self.peer,self.p=combined_fixture()
        new_string(self.peer,self.cap,text=b'unknown-mode');self.peer.put(self.s.module_base+LOCK_RVA,struct.pack('<2I',9,0))
        second=self.refresh().take()
        self.assertEqual(first.prepared,second.prepared)
        self.assertNotEqual(first.binding._runtime_validation._chars,second.binding._runtime_validation._chars)
        self.assertEqual(second.binding._runtime_validation._text,'unknown-mode')

    def test_source_program_identity_uses_exact_wrapper_original_and_role_partition(self):
        wrong=replace(self.cap)
        with self.assertRaisesRegex(Exception,'transformed_program_disagrees'):
            _check_runtime_program(SimpleNamespace(program=self.p),wrong,self.p._program)
        other=combined_fixture()[2]
        with self.assertRaisesRegex(Exception,'original_integrated_disagrees'):
            _RuntimeSelectedProjectionProgram(_ISSUER,self.p._baseline,other)
        with self.assertRaisesRegex(Exception,'exact_compositions'):
            _RuntimeSelectedProjectionProgram(_ISSUER,self.p._baseline,SimpleNamespace(_original=self.cap._original))
        original=self.p._program;self.p._program=original[:-1]
        error=self.rejected();self.assertIn('transformed_program_disagrees',error.record['error']['message'])
        self.assertEqual(self.peer.ends,0)

    def test_baseline_projection_still_rejects_runtime_program_or_wrapper(self):
        for value in (self.p,self.cap,self.p.to_record() if hasattr(self.p,'to_record') else {'complete':True}):
            with self.assertRaisesRegex(ProjectionFreshUnsupported,'private_program_required'):
                refresh_selected_projection(value,self.s,self.c,source_gate=lambda stage:True,host_gate=lambda stage:True,stop=lambda:False)
        with self.assertRaisesRegex(ProjectionFreshUnsupported,'exact_runtime_wrapper'):
            compile_runtime_selected_projection(self.p._descriptor,{}, {},context=self.c)

    def test_saved_json_public_result_and_pending_dict_cannot_be_proof_or_program(self):
        ticket=self.refresh();a=ticket._attempt
        for value in (a._runtime_proof.to_record(),FocusChildrenResult(True,None,'{}'),
                {'node_key':a._runtime_proof._node_key,'chars':a._runtime_proof._chars}):
            with self.assertRaisesRegex(ProjectionFreshUnsupported,'proof_source_or_operation'):
                _require_runtime_proof(value,a,a.nonce,a.io,a.end['packet_id'],a.end)
            with self.assertRaisesRegex(ProjectionFreshUnsupported,'exact_program_required'):
                refresh_runtime_selected_projection(value,self.s,self.c,source_gate=lambda stage:True,host_gate=lambda stage:True,stop=lambda:False)
        with self.assertRaisesRegex(ProjectionFreshUnsupported,'private_proof_issuer'):_CurrentRuntimeProof(object())

    def test_same_proof_rejects_different_io_end_nonce_packet_and_attempt(self):
        ticket=self.refresh();a=ticket._attempt;p=a._runtime_proof
        cases=[(a,object(),a.io,p._packet,a.end),(a,a.nonce,object(),p._packet,a.end),
            (a,a.nonce,a.io,p._packet,dict(a.end)),(a,a.nonce,a.io,p._packet+1,a.end)]
        for args in cases:
            with self.subTest(args=args),self.assertRaisesRegex(ProjectionFreshUnsupported,'proof_source_or_operation'):
                _require_runtime_proof(p,*args)
        fake=SimpleNamespace(program=self.p)
        with self.assertRaises(Exception):_require_runtime_proof(p,fake,a.nonce,a.io,p._packet,a.end)
        a.end['commands']+=1
        with self.assertRaisesRegex(ProjectionFreshUnsupported,'proof_source_or_operation'):
            _require_runtime_proof(p,a,a.nonce,a.io,p._packet,a.end)

    def test_bound_current_request_pairs_runtime_proof_with_exact_new_prepared(self):
        pairs=[];move(self.s,self.cap._original);new_string(self.peer,self.cap)
        def verifier(request):
            def callback(prepared,binding):
                return request.complete(prepared.content,context_fingerprint=prepared.context_fingerprint,
                    binding_fingerprint=prepared.binding_fingerprint)
            pair=self.refresh(request=request,on_prepared=callback).take();pairs.append(pair)
            self.assertIs(pair.readback,request._readback)
            return pair.readback
        result,_=observe(self,verifier)
        self.assertTrue(result.accepted,result);self.assertIs(result.current.content,pairs[0].prepared.content)
        self.assertEqual(pairs[0].binding._runtime_validation._text,'button')

    def test_other_request_same_content_cannot_return_runtime_prepared_pair(self):
        errors=[]
        def verifier(request):
            def callback(prepared,binding):
                readbacks=[]
                def other(req):
                    rb=req.complete(prepared.content,context_fingerprint=prepared.context_fingerprint,
                        binding_fingerprint=prepared.binding_fingerprint);readbacks.append(rb);return rb
                result,_=observe(self,other);self.assertTrue(result.accepted)
                return readbacks[0]
            errors.append(self.rejected(request=request,on_prepared=callback))
            raise RuntimeError('owned_fixture_rejected')
        result,_=observe(self,verifier)
        self.assertFalse(result.accepted)
        self.assertIn('callback_readback_not_current_request',errors[0].record['error']['message'])

    def test_missing_or_dictionary_proof_at_actual_endpoint_is_rejected(self):
        for value in (None,{'complete':True}):
            self.s,self.c,self.cap,self.peer,self.p=combined_fixture()
            with self.subTest(value=value),patch('native.current_runtime_projection._seal_runtime_proof',return_value=value):
                error=self.rejected()
            self.assertIn('proof_source_or_operation',error.record['error']['message'])

    def test_replayed_old_proof_at_next_actual_endpoint_rejected_and_retired(self):
        old_ticket=self.refresh();old=old_ticket._attempt._runtime_proof;old_ticket.take()
        with patch('native.current_runtime_projection._seal_runtime_proof',return_value=old):
            error=self.rejected()
        self.assertIn('proof_source_or_operation_disagrees',error.record['error']['message'])
        self.assertEqual(self.peer.ends,2)

    def test_private_fixture_cross_operation_fields_rejected_at_actual_endpoint(self):
        from native import current_runtime_projection as module
        original=module._seal_runtime_proof
        for mode in ('io','end','nonce','wrapper','original'):
            self.s,self.c,self.cap,self.peer,self.p=combined_fixture()
            def substituted(*args,**kw):
                proof=original(*args,**kw)
                values={name:getattr(proof,name) for name in proof.__dataclass_fields__ if name!='_issuer'}
                if mode=='io':values['_io']=object()
                elif mode=='end':values['_end']=dict(proof._end)
                elif mode=='nonce':values['_nonce']=object()
                elif mode=='wrapper':values['_runtime']=replace(self.cap)
                else:values['_original']=object()
                # Deliberately private fixture issuance, not a public constructor
                # or evidence that a real host can forge a live proof.
                return _CurrentRuntimeProof(_ISSUER,**values)
            with self.subTest(mode=mode),patch.object(module,'_seal_runtime_proof',side_effect=substituted):
                error=self.rejected()
            self.assertIn('proof_source_or_operation_disagrees',error.record['error']['message'])
            self.assertEqual(self.peer.ends,1)

    def test_equal_wrapper_clone_after_compilation_rejected_at_executor_entry(self):
        other=replace(self.cap)
        # Deliberately inject wrong exact runtime object at the private executor
        # boundary; it must not be accepted just because its fields compare equal.
        from native import current_focus_children_refresh as executor
        original=executor.refresh_focus_children
        def changed(*args,**kw):kw['_runtime_dependencies']=other;return original(*args,**kw)
        with patch.object(executor,'refresh_focus_children',side_effect=changed):
            error=self.rejected()
        self.assertIn('executor_runtime_source_changed',error.record['error']['message']);self.assertEqual(self.peer.ends,0)

    def test_runtime_late_change_busy_lock_and_bad_end_never_reach_callback(self):
        for mode in ('late','lock','end'):
            self.s,self.c,self.cap,self.peer,self.p=combined_fixture();self.calls=[]
            if mode=='lock':self.peer.put(self.s.module_base+LOCK_RVA,struct.pack('<2I',0xf0000000,0))
            elif mode=='end':
                def before(word,args):
                    if word=='end':raise ValueError('owned_end_failure')
                self.peer.before=before
            else:
                seen=0
                def before(word,args):
                    nonlocal seen
                    if word=='read' and int(args[0])==self.cap._chars[0]:
                        seen+=1
                        if seen==2:self.peer.put(self.cap._chars[0],b'changed')
                self.peer.before=before
            with self.subTest(mode=mode):self.rejected()
            self.assertFalse(self.calls)

    def test_callback_and_host_failure_discard_runtime_and_prepared_together(self):
        def callback(*_):raise ValueError('owned_callback_failure')
        error=self.rejected(on_prepared=callback);self.assertIn('owned_callback_failure',error.record['error']['message'])
        self.assertEqual(self.peer.ends,1)
        self.s,self.c,self.cap,self.peer,self.p=combined_fixture()
        self.rejected('host_gate_after',host_gate=lambda stage:stage!='after')
        self.assertEqual(self.peer.ends,1)

    def test_runtime_proof_work_and_initial_owner_check_are_in_existing_budgets(self):
        from native import current_runtime_projection as module
        original=module._seal_runtime_proof
        def slow(*args,**kw):self.s.now=1.0;return original(*args,**kw)
        with patch.object(module,'_seal_runtime_proof',side_effect=slow):self.rejected()
        self.s,self.c,self.cap,self.peer,self.p=combined_fixture();original_owner=self.p._require_owner
        def owner(s,c):self.s.now=1.5;return original_owner(s,c)
        self.p._require_owner=owner
        self.rejected('request_deadline');self.assertEqual(self.peer.ends,0)

    def test_source_changed_after_callback_stops_and_retires_both_caps(self):
        def callback(*_):self.cap._io.count+=1;return None
        self.rejected(on_prepared=callback)
        self.assertTrue(self.p._baseline._retired);self.assertTrue(self.p._descriptor._retired)

    def test_take_after_stop_expiry_or_source_retirement_rejects(self):
        for mode in ('stop','age','retire'):
            self.s,self.c,self.cap,self.peer,self.p=combined_fixture();self.stopped=False
            ticket=self.refresh()
            if mode=='stop':self.stopped=True
            elif mode=='age':self.s.now=.75
            else:self.cap.retire()
            with self.subTest(mode=mode),self.assertRaises(Exception):ticket.take()
            self.assertIsNone(ticket._attempt.pair);self.assertTrue(self.cap._original._fence.retired)

    def test_wrong_context_and_session_fail_before_any_native_begin(self):
        for mode in ('session','context'):
            self.s,self.c,self.cap,self.peer,self.p=combined_fixture()
            s,c=(object(),self.c) if mode=='session' else (self.s,replace(self.c))
            with self.subTest(mode=mode),self.assertRaises(Exception):
                refresh_runtime_selected_projection(self.p,s,c,source_gate=lambda stage:True,
                    host_gate=lambda stage:True,stop=lambda:False,clock=lambda:self.s.now)
            self.assertEqual(self.peer.ends,0)

    def test_runtime_projection_optin_preserves_no_optin_native_program_exactly(self):
        s,c,cap,peer,program=combined_fixture();move(s,cap._original);new_string(peer,cap)
        expected=refresh_runtime_dependencies(cap,s,c,clock=lambda:0.0)
        self.assertTrue(expected.complete,expected.to_record())
        s2,c2,cap2,peer2,program2=combined_fixture();move(s2,cap2._original);new_string(peer2,cap2)
        ticket=refresh_runtime_selected_projection(program2,s2,c2,source_gate=lambda stage:True,
            host_gate=lambda stage:True,stop=lambda:False,clock=lambda:0.0)
        pair=ticket.take();a=ticket._attempt
        self.assertEqual(peer.commands,peer2.commands)
        self.assertEqual(expected.to_record()['request_count'],a.io.count)
        self.assertEqual(expected.to_record()['children_group']['native_end'],a.end)
        self.assertEqual(expected.to_record()['current_runtime_dependencies']['input_method_utf8'],pair.binding._runtime_validation._text)
        self.assertFalse(expected.to_record()['projection_binding_verified'])
        self.assertFalse(pair.prepared.product_eligible)

