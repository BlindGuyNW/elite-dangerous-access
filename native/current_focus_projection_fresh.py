"""Research-only selected projection: no JSON authority, enrollment or lease.

Private issuers are a trusted Python code boundary, not a hostile-code sandbox.
Only the modified executor's successful end endpoint may issue the receipt.
The host callback must stage its return, never publish it before take() succeeds.
"""
from dataclasses import dataclass
from copy import deepcopy
from contextlib import contextmanager
import json
import math
import struct
import threading
import time

from native.current_focus_projection_cold import (_ProjectionColdDescriptor,
    compile_projection_cold, canonical)
from native.current_focus_children_recipe import _IntegratedFocusChildrenRecipe
from native.current_menu_content import _Project, _digest, PreparedCurrentMenu
from elite_access.observation_context import CurrentContent, FenceReadback, FenceRequest
from native.module_watch import ModuleWatchReads
from native.current_children_recipe import _packet_accounting
from native.current_focus_children_refresh import MAX_SECONDS as MAX_CAPTURE_SECONDS
from native.current_menu_probe import utc

_ISSUER=object()
MAX_REQUEST_SECONDS=1.5
MAX_RECEIPT_AGE=.75


class ProjectionFreshUnsupported(ValueError):
    def __init__(self,reason,record=None):
        self.reason=reason;self.record=record
        super().__init__('projection_fresh_'+reason)


def fail(reason):raise ProjectionFreshUnsupported(reason)


class _SelectedProjectionProgram:
    def __init__(self,issuer,descriptor,context,owner,root):
        if issuer is not _ISSUER:fail('private_program_issuer_required')
        self._descriptor,self._recipe,self._context=descriptor,descriptor._recipe,context
        self._identity_json=canonical({'owner':owner,'root':root})
        self._retired=False
    def _require_owner(self,session,context):
        if self._retired or context is not self._context:fail('program_retired_or_context_changed')
        self._descriptor._require_owner(session,context)
    def retire(self):
        self._retired=True;self._descriptor.retire();self._recipe._fence.retire()


def compile_selected_projection(descriptor,report,*,context):
    """Cold-only composition; exact capability retained, report is revalidated."""
    if type(descriptor) is not _ProjectionColdDescriptor:fail('private_cold_descriptor_required')
    if type(descriptor._recipe) is not _IntegratedFocusChildrenRecipe:fail('original_integrated_required')
    descriptor._require_owner(descriptor._recipe._io.session,context)
    checked=compile_projection_cold(descriptor._recipe,report,context=context)
    if (checked._rows!=descriptor._rows or checked._scope_json!=descriptor._scope_json or
            checked._cold_prepared!=descriptor._cold_prepared):fail('cold_descriptor_revalidation_disagrees')
    project=_Project(report,context,descriptor._recipe._io.session.module_base)
    project.project()
    return _SelectedProjectionProgram(_ISSUER,descriptor,context,project.owner,project.root)


@dataclass(frozen=True)
class _CurrentReference:
    as3:int
    traits:int
    display:int
    stable_owner_slot:int
    named_owner_slot:int
    index:int
    count:int
    path_to_root:tuple
    packet_id:int


@dataclass(frozen=True)
class _NamedSelection:
    current:_CurrentReference


@dataclass(frozen=True)
class _ScopeSelection:
    current:_CurrentReference
    manager:int
    locked_globally:bool
    propagation_ceiling:None
    rule:str


@dataclass(frozen=True)
class _ConditionalSelection:
    current:_CurrentReference
    manager:int
    condition:str


@dataclass(frozen=True)
class SelectedScopeBinding:
    """A data model, never a publicly constructible authorization capability."""
    named:_NamedSelection
    scope:_ScopeSelection
    conditional:_ConditionalSelection
    _envelope_json:str
    _runtime_validation:object=None
    _literal_validation:object=None
    _local_enabled:bool|None=None
    def to_record(self):
        ref=self.named.current
        record={'index':ref.index,'count':ref.count,'native_packet_id':ref.packet_id,
            'same_current_reference':ref is self.scope.current is self.conditional.current,
            'conditional_rule':self.scope.rule,'conditional_only':True,
            'binding_fingerprint':_digest(json.loads(self._envelope_json)),
            'enabled':None,'selected':None,'global_modal':None,'actual_input_delivery':None,
            'new_row_vm_lookup_verified':False,'object_lifetime':'unknown',
            'current_projection_supported':False,'product_eligible':False,'lease_issued':False}
        if self._runtime_validation is not None:record['runtime_validation']=self._runtime_validation.to_record()
        if self._literal_validation is not None:record['literal_validation']=self._literal_validation.to_record()
        if self._local_enabled is not None:record['local_enabled']=self._local_enabled
        return record


@dataclass(frozen=True)
class PreparedSelection:
    """Exact prepared/readback pair; host still owns later publication gates."""
    prepared:PreparedCurrentMenu
    binding:SelectedScopeBinding
    readback:object


class _FreshReceipt:
    def __init__(self,issuer,attempt,nonce,io,packet,end,focus,at,runtime_proof=None,literal_proof=None):
        if issuer is not _ISSUER:fail('private_receipt_issuer_required')
        self.attempt,self.nonce,self.io,self.packet,self.end=attempt,nonce,io,packet,end
        self.focus,self.at,self.consumed=focus,at,False
        self.runtime_proof=runtime_proof;self.literal_proof=literal_proof
    def consume(self,attempt):
        if self.consumed or attempt is not self.attempt:fail('receipt_consumed_or_attempt_changed')
        self.consumed=True
        attempt.check()
        if (attempt.nonce is not self.nonce or attempt.io is not self.io or
                attempt.end is not self.end):fail('receipt_source_disagrees')
        if self.runtime_proof is not attempt._runtime_proof:fail('receipt_runtime_proof_disagrees')
        if self.runtime_proof is not None:
            from native.current_runtime_projection import _require_runtime_proof
            _require_runtime_proof(self.runtime_proof,attempt,self.nonce,self.io,self.packet,self.end)
        if self.literal_proof is not attempt._literal_proof:fail('receipt_literal_proof_disagrees')
        if self.literal_proof is not None:
            from native.current_literal_projection import _require_literal_proof
            _require_literal_proof(self.literal_proof,attempt,self.nonce,self.io,self.packet,self.end)
        return self.focus


class _ProjectionAttempt:
    def __init__(self,issuer,program,session,context,source_gate,host_gate,stop,on_prepared,clock,request):
        if issuer is not _ISSUER:fail('private_attempt_issuer_required')
        self.program,self.session,self.context=program,session,context
        self.source_gate,self.host_gate,self.stop,self.on_prepared=source_gate,host_gate,stop,on_prepared
        self.clock=clock;self.started=self.last=clock();self.thread=threading.get_ident()
        self.request,self.bound_readback=request,None
        self._runtime_proof=None;self._runtime_plan_verified=False
        self._literal_proof=None;self._literal_plan_verified=False
        self._local_sample=None;self._local_state=None
        self.nonce=self.executor_issuer=self.io=self.end=self.receipt=None
        self.native_started=self.completed=None
        self.pair=None;self.sealed=self.taken=self.failed=False
        self._diagnostics={'schema':1,'events':[],'dropped':0,'truncated':False,'incomplete':False,'pre_endpoint_critical_checks':0,
                           'pre_endpoint_critical_returns':0,'pre_endpoint_critical_failures':0}
        self._diagnostic_verbose=False
    def _mark(self,stage,outcome,wall=None,cpu=None):
        # Diagnostic failures cannot grant authority or replace the real error.
        try:
            if len(self._diagnostics['events'])>=256:
                self._diagnostics['dropped']+=1
                self._diagnostics['truncated']=True
                return
            item={'stage':stage,'outcome':outcome}
            if wall is not None:
                elapsed=time.perf_counter()-wall
                if not math.isfinite(elapsed) or elapsed<0:raise ValueError('diagnostic_wall_invalid')
                item['wall_seconds']=elapsed
            if cpu is not None:
                elapsed=time.process_time()-cpu
                if not math.isfinite(elapsed) or elapsed<0:raise ValueError('diagnostic_cpu_invalid')
                item['cpu_seconds']=elapsed
            self._diagnostics['events'].append(item)
        except Exception:
            self._diagnostics['incomplete']=True
    def _increment_diagnostic(self,key):
        try:
            self._diagnostics[key]+=1
        except Exception:
            self._diagnostics[key]=None
            self._diagnostics['incomplete']=True
    @contextmanager
    def _span(self,stage):
        try:wall,cpu=time.perf_counter(),time.process_time()
        except Exception:
            self._diagnostics['incomplete']=True
            wall=cpu=None
        self._mark(stage,'enter')
        try:
            yield
        except BaseException:
            self._mark(stage,'raise',wall,cpu)
            raise
        else:
            self._mark(stage,'return',wall,cpu)
    def check(self,*,critical=False,full=False):
        if critical and not full and not self._diagnostic_verbose:
            self._increment_diagnostic('pre_endpoint_critical_checks')
            try:result=self._check_impl(critical=critical,full=full)
            except BaseException:
                self._increment_diagnostic('pre_endpoint_critical_failures')
                raise
            self._increment_diagnostic('pre_endpoint_critical_returns')
            return result
        if critical or full:
            with self._span('check_critical_%s_full_%s' % (int(critical),int(full))):
                return self._check_impl(critical=critical,full=full)
        return self._check_impl(critical=critical,full=full)
    def _check_impl(self,*,critical=False,full=False):
        now=self.clock()
        if (self.failed or threading.get_ident()!=self.thread or type(now) not in (int,float) or
                not math.isfinite(now) or type(self.started) not in (int,float) or
                not math.isfinite(self.started) or not self.last<=now or
                not 0<=now-self.started<MAX_REQUEST_SECONDS):fail('request_deadline_or_owner')
        self.last=now
        stopped=self.stop()
        if type(stopped) is not bool or stopped:fail('stopped_or_stop_contract')
        if critical and (self.native_started is None or not 0<=now-self.native_started<MAX_CAPTURE_SECONDS):fail('native_deadline')
        if self.completed is not None and not 0<=now-self.completed<MAX_RECEIPT_AGE:fail('receipt_expired')
        if self.program._retired or self.program._descriptor._retired:fail('program_retired')
        if self.io is not None:
            if self.session.packet_id is not None or self.session.closed or self.session.connection_failed:
                fail('ended_session_changed')
            _packet_accounting(self.io,self.end['packet_id'],ended=True)
        if full:
            if self.io is not None and self._literal_proof is not None:
                from native.current_literal_projection import _literal_integrity
                with self._span('check_literal_integrity'):
                    _literal_integrity(self._literal_proof,self,self.nonce,self.io,self.end['packet_id'],self.end)
            source=getattr(self.program,'_options_local',None)
            if self.io is not None and source is not None:
                from native.current_options_local_enabled import _LocalSample
                sample=self._local_sample
                state=self._local_state
                if type(state) is not tuple or len(state)!=5 or type(sample) is not _LocalSample or sample is not state[0]:
                    fail('local_sample_identity_changed')
                if (type(sample.raw) is not bytes or type(sample.index) is not int or type(sample.packet) is not int or
                        (sample.raw,sample.index,sample.packet,sample.keys) != state[1:] or
                        sample.source is not source or sample.io is not self.io or
                        sample.attempt is not self or sample.nonce is not self.nonce or
                        sample.keys is not source.keys[sample.index]):
                    fail('local_sample_definition_changed')
                if self.pair is not None and (self.pair.prepared.content.local_enabled is not (sample.raw==b'\1') or
                        self.pair.binding._local_enabled is not self.pair.prepared.content.local_enabled):
                    fail('local_sample_prepared_disagrees')
            with self._span('check_program_owner'):
                self.program._require_owner(self.session,self.context)
            if self.request is not None:
                if self.bound_readback is None:self.request.check()
                else:
                    owner=self.request._owner
                    with owner._lock:
                        if (not owner._request_ok(self.request) or
                                self.request._readback is not self.bound_readback):fail('current_request_changed')
        return now
    def gates(self,stage):
        self.check(full=True)
        if self.source_gate(stage) is not True:fail('source_gate_'+stage)
        self.check(full=True)
        if self.host_gate(stage) is not True:fail('host_gate_'+stage)
        self.check(full=True)
        self.check() # Charge the final owner/source checks to age/span too.
    def enter(self,issuer,recipe,session,context,nonce,started,runtime=None,literal=None):
        if (self.nonce is not None or recipe is not self.program._recipe or
                session is not self.session or context is not self.context):fail('executor_source_changed')
        if runtime is not getattr(self.program,'_runtime',None):fail('executor_runtime_source_changed')
        if literal is not getattr(self.program,'_literal',None):fail('executor_literal_source_changed')
        self.executor_issuer,self.nonce,self.native_started=issuer,nonce,started
        self.check(critical=True,full=True)
    def program_checked(self,issuer,nonce,runtime,program):
        if issuer is not self.executor_issuer or nonce is not self.nonce:fail('program_endpoint_issuer_changed')
        from native.current_runtime_projection import _check_runtime_program
        _check_runtime_program(self,runtime,program);self._runtime_plan_verified=True
        self._literal_plan_verified=getattr(self.program,'_literal',None) is not None
    def endpoint(self,issuer,nonce,io,packet,group,focus,*,runtime_proof=None,literal_proof=None,local_sample=None):
        self.check(critical=True,full=True)
        if (issuer is not self.executor_issuer or nonce is not self.nonce or self.receipt is not None or
                type(io) is not ModuleWatchReads or io is self.program._recipe._io or
                io.session is not self.session or self.session.packet_id is not None or
                type(packet) is not int or packet<=self.program._recipe._fence.baseline_packet_id or
                group.get('complete') is not True or group.get('native_packet_id')!=packet or
                len(group.get('children',()))!=len(self.program._descriptor._rows)):
            fail('single_fresh_endpoint_required')
        _packet_accounting(io,packet,ended=True)
        end=group['native_end']
        if (end.get('packet_id')!=packet or end.get('commands')!=io.count or
                end.get('validated') is not True or end.get('pending') is not False or
                end.get('mapping_validation')!='packet_observed_pages_initial_ranges_and_end_v3' or
                any(c.get('native_end')!=end for c in group['children'])):fail('actual_end_disagrees')
        if getattr(self.program,'_runtime',None) is not None:
            from native.current_runtime_projection import _require_runtime_proof
            with self._span('endpoint_runtime_proof'):
                _require_runtime_proof(runtime_proof,self,nonce,io,packet,end)
        elif runtime_proof is not None:fail('unexpected_runtime_proof')
        if getattr(self.program,'_literal',None) is not None:
            from native.current_literal_projection import _require_literal_proof
            with self._span('endpoint_literal_proof'):
                _require_literal_proof(literal_proof,self,nonce,io,packet,end)
            if literal_proof._runtime_proof is not runtime_proof:fail('literal_runtime_proof_identity_disagrees')
        elif literal_proof is not None:fail('unexpected_literal_proof')
        self._runtime_proof=runtime_proof;self._literal_proof=literal_proof
        rows=self.program._descriptor._rows
        index=focus.index_zero_based
        if type(index) is not int or not 0<=index<len(rows):fail('selected_index_not_typed')
        row=rows[index]
        if (focus.as3,focus.traits,focus.display,focus.stable_owner_slot,focus.named_focus_slot,focus.count)!=(
                row.as3,row.traits,row.display,row.stable_owner_slot,row.named_owner_slot,len(rows)):
            fail('selected_identity_not_descriptor_row')
        # Independently tie the index/reference to raw bytes in this actual IO.
        def observed(role):
            values={}
            for key,raw in io.saved.items():
                for off in range(role.size):
                    address=role.address+off
                    if key[0]<=address<key[0]+key[1]:
                        byte=raw[address-key[0]]
                        if values.setdefault(off,byte)!=byte:fail('fresh_role_alias_disagrees')
            if len(values)!=role.size:fail('fresh_role_bytes_missing')
            return bytes(values[i] for i in range(role.size))
        roles={r.name:r for r in self.program._recipe._base_recipe._roles}
        if (observed(roles['current_focus'])!=struct.pack('<Q',row.as3) or
                observed(roles['focused_index'])!=struct.pack('<i',index) or
                any(observed(roles['onehot:'+str(i)])!=bytes([int(i==index)]) for i in range(len(rows)))):
            fail('fresh_typed_focus_disagrees')
        local_enabled=None
        source=getattr(self.program,'_options_local',None)
        if source is not None:
            from native.current_options_local_enabled import _sealed_local
            local_enabled=_sealed_local(source,local_sample,self,nonce,io,packet,index)
            self._local_sample=local_sample
            self._local_state=(local_sample,local_sample.raw,index,packet,local_sample.keys)
        elif local_sample is not None:fail('unexpected_selected_local_sample')
        self.io,self.end=io,end
        now=self.check(critical=True)
        # Runtime proof uses the already checked end-time, never a later reset
        # after proof construction. Its work consumes the same receipt age.
        self.completed=runtime_proof._at if runtime_proof is not None else now
        self.receipt=_FreshReceipt(_ISSUER,self,nonce,io,packet,end,focus,self.completed,runtime_proof,literal_proof)
        with self._span('receipt_consume'):
            bound_focus=self.receipt.consume(self)
        ref=_CurrentReference(row.as3,row.traits,row.display,row.stable_owner_slot,row.named_owner_slot,
            bound_focus.index_zero_based,len(rows),row.path_to_root,packet)
        scope=json.loads(self.program._descriptor._scope_json)
        manager=scope['manager']['as3']
        binding=SelectedScopeBinding(_NamedSelection(ref),
            _ScopeSelection(ref,manager,False,None,scope['rule']),
            _ConditionalSelection(ref,manager,scope['condition']),row._binding_json,runtime_proof,literal_proof,local_enabled)
        with self._span('build_prepared'):
            prepared=_build_prepared(self.program,row,binding)
        self.check(critical=True,full=True)
        with self._span('on_prepared'):
            readback=self.on_prepared(prepared,binding)
        if readback is not None and (type(readback) is not FenceReadback or
                readback.content is not prepared.content or readback.clear_reason is not None or
                readback.context_fingerprint!=prepared.context_fingerprint or
                readback.binding_fingerprint!=prepared.binding_fingerprint):
            fail('callback_readback_not_same_prepared')
        if self.request is None:
            if readback is not None:fail('bound_current_request_required')
        elif (readback is None or readback._request is not self.request or
                self.request._readback is not readback):fail('callback_readback_not_current_request')
        self.bound_readback=readback
        self.check(critical=True,full=True)
        self.pair=PreparedSelection(prepared,binding,readback)
    def seal(self,issuer,nonce):
        if issuer is not self.executor_issuer or nonce is not self.nonce or self.pair is None:fail('endpoint_not_staged')
        self.check(critical=True,full=True);self.check(critical=True);self.sealed=True
    def abort(self):
        self.failed=True;self.pair=None;self.program.retire()


def _build_prepared(program,row,binding):
    """Direct original-schema construction; never edit an old report/result."""
    envelope=json.loads(binding._envelope_json);identity=json.loads(program._identity_json)
    if (binding.named.current is not binding.scope.current or binding.named.current is not binding.conditional.current
            or tuple(envelope['current']['focus_display_path'])!=binding.named.current.path_to_root):
        fail('shared_selected_reference_required')
    control=envelope['current']['control']
    if (control['as3'],control['traits'],control['display'],control['owner_slot'])!=(
            row.as3,row.traits,row.display,row.stable_owner_slot):fail('row_control_identity_disagrees')
    old=program._descriptor._cold_prepared
    content=CurrentContent('menu:'+program._descriptor._context_fingerprint,
        'control:'+_digest({'root':identity['root'],'control':control,'owner':identity['owner']}),
        role=old.content.role,label=row.label,value=None,focused=True,selected=None,enabled=None,visible=None,
        position=row.index+1,count=len(program._descriptor._rows),position_scope=old.content.position_scope,
        local_enabled=binding._local_enabled)
    return PreparedCurrentMenu(content,program._descriptor._context_fingerprint,_digest(envelope),old.scope,
        tuple(tuple(v) for v in envelope['context_texts']),envelope['displayed_value'],envelope['expanded'],
        tuple(tuple(v) for v in envelope['numeric_range']),old.limitations)


class _PreparedSelectionTicket:
    def __init__(self,issuer,attempt):
        if issuer is not _ISSUER:fail('private_ticket_issuer_required')
        self._attempt=attempt
    def take(self):
        a=self._attempt
        try:
            if a.taken or not a.sealed or a.pair is None:fail('ticket_consumed_or_incomplete')
            a.taken=True;a.gates('take')
            pair=a.pair;a.pair=None
            return pair
        except BaseException:a.abort();raise
    def retire(self):self._attempt.abort()
    def to_record(self):
        a=self._attempt
        return {'kind':'private_prepared_selection_research','complete':a.sealed and not a.failed,
            'consumed':a.taken,'native_packet_id':a.end.get('packet_id') if a.end else None,
            'current_projection_supported':False,'current_observation_issued':False,
            'product_eligible':False,'lease_issued':False,'enabled':None,'selected':None,
            'projection_diagnostics':deepcopy(a._diagnostics)}


def refresh_selected_projection(program,session,context,*,source_gate,host_gate,stop,
        on_prepared=lambda prepared,binding:None,request=None,emit=lambda row:None,clock=time.monotonic,utc_now=utc):
    """Trusted host gates return exact True; stop returns exact bool.

    on_prepared runs inside the native critical span. It must only stage its
    output. No callback side effect can be rolled back by this research helper.
    """
    if type(program) is not _SelectedProjectionProgram:fail('private_program_required')
    return _refresh_selected_projection_impl(program,session,context,source_gate=source_gate,host_gate=host_gate,
        stop=stop,on_prepared=on_prepared,request=request,emit=emit,clock=clock,utc_now=utc_now)


def _refresh_selected_projection_impl(program,session,context,*,source_gate,host_gate,stop,
        on_prepared,request,emit,clock,utc_now):
    a=None
    try:
        if not all(callable(v) for v in (source_gate,host_gate,stop,on_prepared,clock)):fail('host_callbacks_required')
        if request is not None and type(request) is not FenceRequest:fail('exact_current_request_required')
        a=_ProjectionAttempt(_ISSUER,program,session,context,source_gate,host_gate,stop,on_prepared,clock,request)
        a.gates('before')
        from native.current_focus_children_refresh import refresh_focus_children
        runtime_args={'_runtime_dependencies':program._runtime} if getattr(program,'_runtime',None) is not None else {}
        if getattr(program,'_literal',None) is not None:runtime_args['_literal_metadata']=program._literal
        result=refresh_focus_children(program._recipe,session,context,emit=emit,clock=clock,utc_now=utc_now,
            _projection_attempt=a,**runtime_args)
        if not result.complete or not a.sealed:
            raise ProjectionFreshUnsupported('executor_incomplete',result.to_record())
        a.gates('after')
        return _PreparedSelectionTicket(_ISSUER,a)
    except BaseException:
        if a is not None:a.abort()
        else:program.retire()
        raise
