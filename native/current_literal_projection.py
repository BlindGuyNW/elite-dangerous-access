"""Explicit literal/runtime/current-selection composition; research only.

Expected labels and identities remain cold descriptor data. Opaque bytes are
validation diagnostics and never enter Prepared or its fingerprint envelope.
"""
from dataclasses import dataclass,fields,is_dataclass
import time

from native.current_focus_literal_metadata import (_LiteralMetadata,_LiteralRun,
    compile_literal_metadata,_role_snapshot,_roles_match,_same_sealed_tuple)
from native.current_runtime_projection import (_RuntimeSelectedProjectionProgram,
    compile_runtime_selected_projection,_freeze_program,_runtime_program)
from native.current_focus_projection_fresh import (_ProjectionAttempt,
    _refresh_selected_projection_impl,ProjectionFreshUnsupported)
from native.current_focus_projection_cold import canonical
from native.module_watch import ModuleWatchReads
from native.current_children_recipe import _packet_accounting
from native.current_menu_probe import utc
from native.current_cold_source_guard import _freeze,_same

_ISSUER=object()
def fail(reason):raise ProjectionFreshUnsupported('literal_'+reason)

@dataclass(frozen=True)
class _ProgramDefinition:
    self_ref:object
    runtime_program:object
    runtime:object
    literal:object
    original:object
    descriptor:object
    context:object
    identity_json:str
    runtime_vector:tuple
    literal_vector:tuple
    literal_definition:object
    literal_roles:tuple
    baseline:object
    descriptor_state:tuple
    runtime_frame:object
    literal_frame:object
    options_local:object

def _immutable(value):
    """Primitive snapshots, never equality delegated to caller objects."""
    if type(value) in (str,bytes,int,float,bool,type(None)):return (type(value),value)
    if type(value)is tuple:return tuple(_immutable(v) for v in value)
    if type(value)is list:return ('list',tuple(_immutable(v) for v in value))
    if type(value)is dict:return ('dict',tuple((_immutable(k),_immutable(v)) for k,v in value.items()))
    if is_dataclass(value):return (type(value),tuple((f.name,_immutable(getattr(value,f.name))) for f in fields(value)))
    fail('descriptor_nonprimitive_state')

def _descriptor_state(d):
    return (_immutable(d._rows),d._scope_json,_immutable(d._cold_prepared),
        d._context_fingerprint,_immutable(d._source_proofs))

class _LiteralSelectedProjectionProgram:
    def __init__(self,issuer,runtime_program,literal,*,report=None):
        if issuer is not _ISSUER:fail('private_program_issuer_required')
        if type(runtime_program)is not _RuntimeSelectedProjectionProgram or type(literal)is not _LiteralMetadata:fail('exact_compositions_required')
        if (literal._runtime is not runtime_program._runtime or literal._original is not runtime_program._recipe
            or literal._context is not runtime_program._context):fail('source_compositions_disagree')
        runtime_program._require_owner(literal._io.session,literal._context)
        literal._require_owner(literal._io.session,literal._context)
        source=_runtime_program(literal._original,literal._runtime)
        source_frame=_freeze(source)
        if not source_frame.immutable or not _same(runtime_program._program,source_frame):fail('runtime_source_vector_disagrees')
        state=_LiteralRun(literal,source)
        self._runtime_program=runtime_program;self._literal=literal
        self._recipe=runtime_program._recipe;self._runtime=runtime_program._runtime
        self._descriptor=runtime_program._descriptor;self._context=runtime_program._context
        self._identity_json=runtime_program._identity_json
        self._program=_freeze_program(state.program);self._retired=False
        self._options_local=None
        if self._descriptor._cold_prepared.scope=='supported_options':
            from native.current_options_local_enabled import compile_local_source
            self._options_local=compile_local_source(self._descriptor,report,self._program,literal)
        runtime_frame=_freeze(runtime_program._program);literal_frame=_freeze(self._program)
        if not runtime_frame.immutable or not literal_frame.immutable:fail('immutable_typed_vectors_required')
        self._definition=_ProgramDefinition(self,runtime_program,self._runtime,literal,self._recipe,
            self._descriptor,self._context,self._identity_json,runtime_program._program,self._program,
            literal._definition,_role_snapshot(literal._roles),runtime_program._baseline,_descriptor_state(self._descriptor),
            runtime_frame,literal_frame,self._options_local)
        self._require_owner(literal._io.session,literal._context)
    def _check_definition(self):
        d=self._definition
        if (type(d)is not _ProgramDefinition or d.self_ref is not self or self._retired
            or self._runtime_program is not d.runtime_program or self._runtime is not d.runtime
            or self._literal is not d.literal or self._recipe is not d.original or self._descriptor is not d.descriptor
            or self._context is not d.context or self._identity_json!=d.identity_json or self._program is not d.literal_vector
            or self._runtime_program._program is not d.runtime_vector
            or not _same(self._program,d.literal_frame) or not _same(self._runtime_program._program,d.runtime_frame)
            or self._runtime_program._recipe is not self._recipe or self._runtime_program._runtime is not self._runtime
            or self._runtime_program._descriptor is not self._descriptor or self._runtime_program._context is not self._context
            or self._runtime_program._identity_json!=d.identity_json
            or self._runtime_program._baseline is not d.baseline
            or d.baseline._descriptor is not self._descriptor or d.baseline._recipe is not self._recipe
            or d.baseline._context is not self._context or d.baseline._identity_json!=d.identity_json
            or self._descriptor._recipe is not self._recipe or self._descriptor._context is not self._context
            or _descriptor_state(self._descriptor)!=d.descriptor_state
            or self._options_local is not d.options_local
            or self._literal._definition is not d.literal_definition
            or not _roles_match(self._literal._roles,d.literal_roles)):fail('program_definition_changed')
        if self._options_local is not None:self._options_local.require(self._descriptor)
    def _require_owner(self,session,context):
        self._check_definition()
        if context is not self._context:fail('context_changed')
        # These are exactly the local guards of RuntimeSelected, Selected and
        # ColdDescriptor. Their common original._require_owner was otherwise
        # reached three times. Literal below executes that SAME original guard
        # and runtime partition guard once, with no caching between boundaries.
        if (self._runtime_program._retired or self._runtime_program._baseline._retired
            or self._descriptor._retired or self._runtime._original is not self._recipe):fail('projection_composition_retired')
        self._literal._require_owner(session,context)
    def retire(self):
        self._retired=True;self._runtime_program.retire();self._literal.retire()
    def _matches_actual_program(self,program):
        self._check_definition()
        return _same(_freeze_program(program),self._definition.literal_frame)

def compile_literal_selected_projection(descriptor,literal,report,*,context):
    if type(literal)is not _LiteralMetadata:fail('exact_literal_capability_required')
    literal._require_owner(literal._io.session,context)
    runtime_program=compile_runtime_selected_projection(descriptor,literal._runtime,report,context=context)
    checked=compile_literal_metadata(literal._runtime,report,context)
    if (checked._definition.role_snapshot!=literal._definition.role_snapshot or
        checked._unsupported_json!=literal._unsupported_json):fail('cold_literal_revalidation_disagrees')
    return _LiteralSelectedProjectionProgram(_ISSUER,runtime_program,literal,report=report)

def _runtime_base(program):
    if type(program)is _RuntimeSelectedProjectionProgram:return program
    if type(program)is not _LiteralSelectedProjectionProgram:fail('exact_program_required')
    program._check_definition()
    return program._runtime_program

def _ledger(io):
    """Local mutable-ledger tamper check, not expected semantics or memory proof."""
    if type(io)is not ModuleWatchReads or type(io.count)is not int:fail('fresh_ledger_type')
    def int_tuple(key,size):
        if type(key)is not tuple or len(key)!=size or any(type(v)is not int for v in key):fail('fresh_ledger_integer_key')
    def raw_entries(mapping,size):
        if type(mapping)is not dict:fail('fresh_ledger_mapping_type')
        entries=[]
        for key,raw in mapping.items():
            int_tuple(key,size)
            if type(raw)is not bytes or len(raw)!=key[1]:fail('fresh_ledger_raw_type')
            entries.append((key,raw))
        return tuple(entries)
    objects=[]
    if type(io.objects)is not dict:fail('fresh_object_ledger_mapping_type')
    for key,value in io.objects.items():
        if (type(key)is not tuple or len(key)!=3 or type(key[0])is not int or type(key[1])is not int
            or type(key[2])is not tuple):fail('fresh_object_ledger_type')
        for field in key[2]:int_tuple(field,2)
        fields=raw_entries(value,2)
        if tuple(k for k,v in fields)!=key[2]:fail('fresh_object_field_order')
        objects.append((key,fields))
    return (io.count,raw_entries(io.saved,5),raw_entries(io.modules,2),tuple(objects))

def _ledger_matches(io, snapshot):
    """Recheck all mutable maps and their insertion order against the seal."""
    if type(io) is not ModuleWatchReads or type(io.count) is not int or io.count != snapshot[0]:
        return False

    def raw_matches(mapping, expected):
        if type(mapping) is not dict or len(mapping) != len(expected):
            return False
        for (key, raw), (original_key, original_raw) in zip(mapping.items(), expected):
            if ((key is not original_key and not _same_sealed_tuple(key, original_key))
                    or type(raw) is not bytes or raw != original_raw):
                return False
        return True

    if not raw_matches(io.saved, snapshot[1]) or not raw_matches(io.modules, snapshot[2]):
        return False
    if type(io.objects) is not dict or len(io.objects) != len(snapshot[3]):
        return False
    return all((key is original_key or _same_sealed_tuple(key, original_key))
               and raw_matches(fields, original_fields)
               for (key, fields), (original_key, original_fields) in zip(io.objects.items(), snapshot[3]))


@dataclass(frozen=True,init=False)
class _CurrentLiteralProof:
    _issuer:object
    _self_ref:object
    _seal_snapshot:tuple
    _runtime_proof:object
    _runtime_state:tuple
    _attempt:object
    _program:object
    _literal:object
    _runtime:object
    _original:object
    _context:object
    _session:object
    _io:object
    _nonce:object
    _packet:int
    _end:object
    _end_json:str
    _at:float
    _roles:tuple
    _values:tuple
    _changed:tuple
    _ledger_snapshot:tuple
    def __init__(self,issuer,**values):
        if issuer is not _ISSUER:fail('private_proof_issuer_required')
        if set(values)!=(set(self.__dataclass_fields__)-{'_issuer','_self_ref','_seal_snapshot'}):fail('private_proof_shape')
        object.__setattr__(self,'_issuer',issuer)
        object.__setattr__(self,'_self_ref',self)
        for key,value in values.items():object.__setattr__(self,key,value)
        object.__setattr__(self,'_seal_snapshot',_proof_state(self))
    def to_record(self):
        changed_nodes={key[0] for key in self._changed}
        return {'kind':'current_literal_validation_research','native_packet_id':self._packet,
            'classified_nodes':len(self._values),'changed_nodes':len(changed_nodes),'changed_owned_aliases':len(self._changed),
            'late_owned4_reads':len(self._changed),'opaque_native_meaning_verified':False,
            'validation_dependency_only':True,'changes_prepared_semantic_fingerprint':False,
            'changes_prepared_binding_fingerprint':False,'current_projection_supported':False,
            'product_eligible':False,'lease_issued':False,'enabled':None,'selected':None,
            'values':[{'node':hex(node),'opaque4_hex':raw.hex(),
                'late_rechecked':node in changed_nodes} for node,raw in self._values]}

def _seal_literal_proof(issuer,attempt,nonce,literal,io,packet,end,state,at,*,runtime_proof):
    from native.current_focus_children_refresh import _PROJECTION_END_ISSUER
    if (issuer is not _PROJECTION_END_ISSUER or type(attempt)is not _ProjectionAttempt
        or type(attempt.program)is not _LiteralSelectedProjectionProgram or attempt.executor_issuer is not issuer
        or attempt.nonce is not nonce or literal is not attempt.program._literal
        or not attempt._runtime_plan_verified or not attempt._literal_plan_verified):fail('successful_private_endpoint_required')
    from native.current_runtime_projection import _require_runtime_proof
    _require_runtime_proof(runtime_proof,attempt,nonce,io,packet,end)
    attempt.check(critical=True,full=True)
    if (type(state)is not _LiteralRun or state.cap is not literal or state.io is not io or state.packet!=packet
        or not state._recorded or state.late_done!=len(state.changed) or not state._late_started
        or type(io)is not ModuleWatchReads or io is literal._io or io.session is not attempt.session
        or io.session.packet_id is not None):fail('same_actual_run_required')
    _packet_accounting(io,packet,ended=True)
    if (type(end)is not dict or type(end.get('packet_id'))is not int or end['packet_id']!=packet
        or type(end.get('commands'))is not int or end['commands']!=io.count or end.get('validated')is not True
        or end.get('pending')is not False or end.get('mapping_validation')!='packet_observed_pages_initial_ranges_and_end_v3'
        or end.get('anchor_validation')!='per_request_and_end'):fail('actual_end_required')
    by_key={key:r for r in literal._roles for key in r.owners}
    if (len(state.observed)!=len(by_key) or set(state.observed)!=set(by_key)
        or set(state.current)!={r.node for r in literal._roles}):fail('actual_forward_coverage_disagrees')
    changed=tuple(key for key in reversed(state.observed) if state.current[by_key[key].node]!=by_key[key].header[24:28])
    if changed!=state.changed:fail('actual_changed_owner_order_disagrees')
    for r in literal._roles:
        raw=state.current[r.node]
        if type(raw)is not bytes or len(raw)!=4:fail('current_opaque_shape')
        expected=r.header[:24]+raw+r.header[28:]
        if any(io.saved.get(key)!=expected for key in r.owners):fail('literal_forward_not_same_io')
        if r.char_key is not None and io.saved.get(r.char_key)!=r.literal:fail('literal_character_not_source')
    for node,n,slot,owner,span in changed:
        if io.saved.get((node+24,4,slot,owner,span))!=state.current[node]:fail('literal_late_not_same_io')
    attempt.check(critical=True,full=True)
    return _CurrentLiteralProof(_ISSUER,_attempt=attempt,_program=attempt.program,_literal=literal,
        _runtime_proof=runtime_proof,_runtime_state=_runtime_proof_state(runtime_proof),
        _runtime=literal._runtime,_original=literal._original,_context=attempt.context,_session=attempt.session,
        _io=io,_nonce=nonce,_packet=packet,_end=end,_end_json=canonical(end),_at=at,
        _roles=_role_snapshot(literal._roles),_values=tuple(sorted(state.current.items())),_changed=changed,
        _ledger_snapshot=_ledger(io))

def _proof_state(p):
    return ((type(p._at),p._at),p._roles,p._values,p._changed,p._ledger_snapshot,p._runtime_proof,p._runtime_state)

def _runtime_proof_state(p):
    from native.current_runtime_projection import _CurrentRuntimeProof,_ISSUER as RUNTIME_ISSUER
    if type(p)is not _CurrentRuntimeProof or p._issuer is not RUNTIME_ISSUER:fail('exact_runtime_proof_required')
    return _immutable((p._packet,p._at,p._end_json,p._field_keys,p._node_key,p._chars_key,
        p._header,p._chars,p._pointer,p._locks,p._text))

def _literal_integrity(proof,attempt,nonce,io,packet,end):
    if (type(proof)is not _CurrentLiteralProof or proof._issuer is not _ISSUER or proof._self_ref is not proof
        or type(attempt)is not _ProjectionAttempt or type(attempt.program)is not _LiteralSelectedProjectionProgram
        or proof._attempt is not attempt or proof._program is not attempt.program
        or proof._literal is not attempt.program._literal or proof._runtime is not attempt.program._runtime
        or proof._original is not attempt.program._recipe or proof._context is not attempt.context
        or proof._session is not attempt.session or proof._io is not io or proof._nonce is not nonce
        or type(proof._packet)is not int or type(packet)is not int or proof._packet!=packet
        or proof._end is not end or proof._end_json!=canonical(end)
        or (type(proof._at),proof._at)!=proof._seal_snapshot[0]
        or any(now is not sealed for now,sealed in zip((proof._roles,proof._values,proof._changed,proof._ledger_snapshot),proof._seal_snapshot[1:]))
        or proof._runtime_proof is not proof._seal_snapshot[5] or proof._runtime_state is not proof._seal_snapshot[6]
        or _runtime_proof_state(proof._runtime_proof)!=proof._runtime_state
        or not _roles_match(proof._literal._roles,proof._roles) or not _ledger_matches(io,proof._ledger_snapshot)
        or not attempt._literal_plan_verified):fail('proof_source_or_operation_disagrees')
    rp=proof._runtime_proof
    if (rp._attempt is not attempt or rp._runtime is not proof._runtime or rp._original is not proof._original
        or rp._context is not proof._context or rp._session is not proof._session or rp._io is not io
        or rp._nonce is not nonce or rp._end is not end
        or attempt.io is not None and attempt._runtime_proof is not rp):fail('runtime_proof_operation_disagrees')

def _require_literal_proof(proof,attempt,nonce,io,packet,end):
    _literal_integrity(proof,attempt,nonce,io,packet,end)
    attempt.check(critical=True,full=True)
    if not 0<=attempt.last-proof._at<.75:fail('proof_expired')

def refresh_literal_selected_projection(program,session,context,*,source_gate,host_gate,stop,
        on_prepared=lambda prepared,binding:None,request=None,emit=lambda row:None,clock=time.monotonic,utc_now=utc):
    if type(program)is not _LiteralSelectedProjectionProgram:fail('exact_program_required')
    return _refresh_selected_projection_impl(program,session,context,source_gate=source_gate,host_gate=host_gate,
        stop=stop,on_prepared=on_prepared,request=request,emit=emit,clock=clock,utc_now=utc_now)
