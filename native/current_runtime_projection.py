"""Private research composition. Runtime values are validation bytes, not enums."""
from dataclasses import dataclass
import struct
import time
from types import SimpleNamespace

from native.current_focus_projection_fresh import (_SelectedProjectionProgram,_ProjectionAttempt,
    compile_selected_projection,_refresh_selected_projection_impl,ProjectionFreshUnsupported)
from native.current_focus_projection_cold import canonical
from native.current_focus_runtime_dependencies import (_RuntimeDependencies,_transform,_locks,
    _old_anchor_guard,LOCK_RVA,LATE_LOCKS_REQUEST,MAX_STRING,compile_runtime_dependencies)
from native.current_focus_children_recipe import _IntegratedFocusChildrenRecipe
from native.module_watch import ModuleWatchReads
from native.current_children_recipe import _packet_accounting
from native.current_menu_probe import utc

_ISSUER=object()


def fail(reason):raise ProjectionFreshUnsupported('runtime_'+reason)


def _freeze_program(program):
    return tuple((kind,args,tuple(sorted(expected.items())) if type(expected) is dict else expected,size,role)
                 for kind,args,expected,size,role in program)


def _runtime_program(original,runtime):
    from native.current_focus_children_refresh import _plan
    base=original._base_recipe
    proxy=SimpleNamespace(_roles=base._roles,_roster=base._roster,_base=base._base,
        _segments=original._segments,_objects=original._objects,_modules=original._modules,
        _text_refresh=base._text_refresh)
    program,*_= _plan(proxy)
    # _transform proves exact delegated key coverage, owner/span/source bytes and
    # lock-byte coverage; all other original bytes retain their previous role.
    return _freeze_program(_transform(runtime,program))


class _RuntimeSelectedProjectionProgram:
    def __init__(self,issuer,baseline,runtime):
        if issuer is not _ISSUER:fail('private_program_issuer_required')
        if type(baseline) is not _SelectedProjectionProgram or type(runtime) is not _RuntimeDependencies:
            fail('exact_compositions_required')
        if runtime._original is not baseline._recipe:fail('original_integrated_disagrees')
        self._baseline,self._runtime=baseline,runtime
        self._recipe,self._descriptor,self._context=baseline._recipe,baseline._descriptor,baseline._context
        self._identity_json=baseline._identity_json
        self._retired=False
        self._require_owner(self._recipe._io.session,self._context)
        self._program=_runtime_program(self._recipe,runtime)
    def _require_owner(self,session,context):
        if self._retired or self._runtime._original is not self._recipe:fail('program_retired_or_original_changed')
        self._baseline._require_owner(session,context)
        self._runtime._require_owner(session,context)
    def retire(self):
        self._retired=True;self._baseline.retire();self._runtime.retire()


def compile_runtime_selected_projection(descriptor,runtime,report,*,context):
    if type(runtime) is not _RuntimeDependencies:fail('exact_runtime_wrapper_required')
    if type(runtime._original) is not _IntegratedFocusChildrenRecipe:fail('exact_original_integrated_required')
    baseline=compile_selected_projection(descriptor,report,context=context)
    if runtime._original is not baseline._recipe:fail('original_integrated_disagrees')
    runtime._require_owner(baseline._recipe._io.session,context)
    checked=compile_runtime_dependencies(runtime._original,report,context)
    if checked!=runtime:fail('runtime_cold_revalidation_disagrees')
    return _RuntimeSelectedProjectionProgram(_ISSUER,baseline,runtime)


@dataclass(frozen=True,init=False)
class _CurrentRuntimeProof:
    _issuer:object
    _attempt:object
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
    _field_keys:tuple
    _node_key:tuple
    _chars_key:tuple
    _header:bytes
    _chars:bytes
    _pointer:bytes
    _locks:bytes
    _text:str
    def __init__(self,issuer,**values):
        if issuer is not _ISSUER:fail('private_proof_issuer_required')
        if set(values)!=(set(self.__dataclass_fields__)-{'_issuer'}):fail('private_proof_shape')
        object.__setattr__(self,'_issuer',issuer)
        for name,value in values.items():object.__setattr__(self,name,value)
    def to_record(self):
        fast,slow=_locks(self._locks)
        return {'input_method_utf8':self._text,'utf8_bytes_hex':self._chars.hex(),
            'string_header_hex':self._header.hex(),'pointer_bytes_hex':self._pointer.hex(),
            'registry_fast_lock_raw':fast,'registry_slow_lock_raw':slow,
            'native_packet_id':self._packet,'validation_dependency_only':True,
            'input_method_semantic_mapping_verified':False,'original_property_dispatch_verified':False,
            'changes_prepared_semantic_fingerprint':False,'current_projection_supported':False,
            'product_eligible':False,'lease_issued':False,'enabled':None,'selected':None}


def _runtime_program_type(program):
    if type(program) is _RuntimeSelectedProjectionProgram:return True
    from native.current_literal_projection import _LiteralSelectedProjectionProgram,_runtime_base
    if type(program) is not _LiteralSelectedProjectionProgram:return False
    _runtime_base(program)
    return True

def _projection_vector_equal(program,actual):
    if type(program)is _RuntimeSelectedProjectionProgram:return _freeze_program(actual)==program._program
    from native.current_literal_projection import _LiteralSelectedProjectionProgram
    return type(program)is _LiteralSelectedProjectionProgram and program._matches_actual_program(actual)


def _check_runtime_program(attempt,runtime,program):
    if (type(attempt) is not _ProjectionAttempt or
            not _runtime_program_type(attempt.program) or
            runtime is not attempt.program._runtime or runtime._original is not attempt.program._recipe or
            not _projection_vector_equal(attempt.program,program)):fail('transformed_program_disagrees')


def _seal_runtime_proof(issuer,attempt,nonce,runtime,io,packet,end,pending,at):
    # A pending dictionary is not sufficient: only this actual executor success
    # call, with its private attempt, issuer/nonce and same ended IO may seal it.
    from native.current_focus_children_refresh import _PROJECTION_END_ISSUER
    if (issuer is not _PROJECTION_END_ISSUER or type(attempt) is not _ProjectionAttempt or
            attempt.executor_issuer is not issuer or attempt.nonce is not nonce or
            not _runtime_program_type(attempt.program) or
            runtime is not attempt.program._runtime or runtime._original is not attempt.program._recipe or
            not attempt._runtime_plan_verified):fail('successful_private_endpoint_required')
    attempt.check(critical=True,full=True)
    if (type(io) is not ModuleWatchReads or io is runtime._io or io.session is not attempt.session or
            io.session.packet_id is not None or type(packet) is not int or
            packet<=runtime._original._fence.baseline_packet_id):fail('single_fresh_io_required')
    _packet_accounting(io,packet,ended=True)
    if (type(end) is not dict or end.get('packet_id')!=packet or end.get('commands')!=io.count or
            end.get('validated') is not True or end.get('pending') is not False or
            end.get('mapping_validation')!='packet_observed_pages_initial_ranges_and_end_v3' or
            end.get('anchor_validation')!='per_request_and_end' or end.get('atomic_snapshot') is not False or
            end.get('aba_excluded') is not False):fail('actual_end_required')
    if type(pending) is not dict or set(pending)!={'node_key','chars_key','header','chars','pointer','locks','text'}:
        fail('runtime_pending_shape')
    nk,ck=pending['node_key'],pending['chars_key']
    header,chars,pointer,locks=(pending[k] for k in ('header','chars','pointer','locks'))
    if (type(header) is not bytes or len(header)!=40 or type(pointer) is not bytes or len(pointer)!=8 or
            type(chars) is not bytes or not 1<=len(chars)<=MAX_STRING or
            type(nk) is not tuple or len(nk)!=5 or type(ck) is not tuple or len(ck)!=5):fail('runtime_raw_shape')
    node,=struct.unpack('<Q',pointer);char_address,=struct.unpack_from('<Q',header)
    size,=struct.unpack_from('<I',header,32)
    if (nk!=(node,40,runtime._field[0],node,40) or ck!=(char_address,size,node,char_address,size) or
            size!=len(chars) or io.saved.get(nk)!=header or io.saved.get(ck)!=chars or
            any(io.saved.get(key)!=pointer for key in runtime._field_keys) or
            io.modules.get((LOCK_RVA,8))!=locks):fail('runtime_raw_not_same_fresh_io')
    _locks(locks)
    if io.modules.get(LATE_LOCKS_REQUEST)!=locks[-LATE_LOCKS_REQUEST[1]:]:fail('late_lock_raw_not_same_fresh_io')
    try:text=chars.decode('utf8','strict')
    except UnicodeDecodeError:fail('runtime_utf8')
    if '\0' in text or text!=pending['text']:fail('runtime_text_disagrees')
    _old_anchor_guard(runtime,io,node,char_address)
    attempt.check(critical=True,full=True)
    return _CurrentRuntimeProof(_ISSUER,_attempt=attempt,_runtime=runtime,_original=runtime._original,
        _context=attempt.context,_session=attempt.session,_io=io,_nonce=nonce,_packet=packet,_end=end,_end_json=canonical(end),
        _at=at,_field_keys=runtime._field_keys,_node_key=nk,_chars_key=ck,_header=header,_chars=chars,
        _pointer=pointer,_locks=locks,_text=text)


def _require_runtime_proof(proof,attempt,nonce,io,packet,end):
    if (type(proof) is not _CurrentRuntimeProof or proof._issuer is not _ISSUER or
            not _runtime_program_type(attempt.program) or
            proof._attempt is not attempt or proof._runtime is not attempt.program._runtime or
            proof._original is not attempt.program._recipe or proof._context is not attempt.context or
            proof._session is not attempt.session or proof._io is not io or proof._nonce is not nonce or
            proof._packet!=packet or proof._end is not end or canonical(end)!=proof._end_json or
            not attempt._runtime_plan_verified):
        fail('proof_source_or_operation_disagrees')
    attempt.check(critical=True,full=True)
    if not 0<=attempt.last-proof._at<.75:fail('proof_expired')


def refresh_runtime_selected_projection(program,session,context,*,source_gate,host_gate,stop,
        on_prepared=lambda prepared,binding:None,request=None,emit=lambda row:None,clock=time.monotonic,utc_now=utc):
    if type(program) is not _RuntimeSelectedProjectionProgram:fail('exact_program_required')
    return _refresh_selected_projection_impl(program,session,context,source_gate=source_gate,host_gate=host_gate,
        stop=stop,on_prepared=on_prepared,request=request,emit=emit,clock=clock,utc_now=utc_now)
