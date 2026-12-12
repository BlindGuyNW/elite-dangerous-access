"""Isolated whole focus/children research executor. No process, loader or product API."""
from contextlib import contextmanager, nullcontext
from collections import deque
from dataclasses import dataclass
from types import SimpleNamespace
import json
import math
import struct
import time
from native.current_focus_children_recipe import _IntegratedFocusChildrenRecipe
from native.current_children_recipe import (_read_current_children_packet_owner as _read_current_children, _finish_children_packets,
    _packet_accounting, _check_moved_anchors)
from native.current_registered_dispatch import same_dispatch_record
from native.current_text_fence import CurrentTextFence
from native.module_watch import ModuleWatchReads
from native.current_menu_probe import Limits, utc

MAX_SECONDS=1.0
MAX_REQUESTS=12000
MAX_BYTES=4*1024*1024
PENDING='packet_observed_pages_ranges_end_pending_v3'
ENDED='packet_observed_pages_initial_ranges_and_end_v3'
_PROJECTION_END_ISSUER=object()

class FocusChildrenUnsupported(ValueError): pass
def _fail(reason): raise FocusChildrenUnsupported('focus_children_refresh_'+reason)
def _overlap(a,b): return a[0]<b[1] and b[0]<a[1]

@dataclass(frozen=True)
class ResearchFocus:
    as3:int
    traits:int
    display:int
    stable_owner_slot:int
    named_focus_slot:int
    index_zero_based:int
    count:int

@dataclass(frozen=True)
class FocusChildrenResult:
    complete:bool
    focus:ResearchFocus|None
    _record_json:str
    def to_record(self): return json.loads(self._record_json)

def _plan(recipe):
    """Reject unsupported classification instead of silently dropping bytes."""
    roles, roster = recipe._roles, recipe._roster
    if not 1 <= len(roster) <= 32 or type(recipe._text_refresh) is not CurrentTextFence:
        _fail('roster_or_existing_text_recipe_unsupported')
    names = {'current_focus': 8, 'focused_index': 4,
             **{'onehot:' + str(i): 1 for i in range(len(roster))}}
    by_name = {role.name: role for role in roles}
    if len(by_name) != len(roles) or set(by_name) != set(names):
        _fail('dynamic_role_set_unsupported')
    addresses = {}
    for name, role in by_name.items():
        if (role.size != names[name] or type(role.expected) is not bytes or len(role.expected) != role.size
                or not role.binding_identity):
            _fail('dynamic_role_shape_unsupported')
        for offset in range(role.size):
            if role.address + offset in addresses:
                _fail('dynamic_roles_overlap')
            addresses[role.address + offset] = (name, offset)
    if len({row['as3'] for row in roster}) != len(roster):
        _fail('duplicate_roster')
    program, dynamic, coverage = [], [], {name: set() for name in names}
    for rva, raw in recipe._modules:
        program.append(('module', (rva, len(raw)), raw, len(raw), 'fixed'))
    for segment in recipe._segments:
        address, size, slot, owner, span = segment.request
        raw, role = segment.expected, segment.role
        if role != 'fixed' and role not in by_name:
            _fail('dynamic_segment_role_unsupported')
        if (any(type(v) is not int for v in segment.request) or slot % 8 or
                not 0 < owner <= address < address + size <= owner + span < 1 << 47 or
                not 0 < slot < slot + 8 < 1 << 47 or not 1 <= size <= 4096 or
                not 1 <= span <= 1048576 or type(raw) is not bytes or len(raw) != size):
            _fail('heap_segment_shape_unsupported')
        if any(byte in addresses for byte in range(slot, slot + 8)):
            _fail('unresolved_dynamic_owner')
        for offset in range(size):
            position = addresses.get(address + offset)
            if role == 'fixed':
                if position is not None:
                    _fail('dynamic_byte_in_fixed_segment')
            else:
                if position is None or position[0] != role:
                    _fail('dynamic_segment_contains_unclassified_byte')
                definition = by_name[role]
                if (raw[offset] != definition.expected[position[1]] or owner != definition.owner):
                    _fail('dynamic_segment_definition_disagrees')
                coverage[role].add(position[1])
        entry = ('read', segment.request, raw, size, role)
        program.append(entry)
        if role != 'fixed':
            dynamic.append(entry)
    if any(coverage[name] != set(range(size)) for name, size in names.items()):
        _fail('dynamic_byte_coverage_incomplete')
    for obj in recipe._objects:
        for off, size in obj.fields:
            if any(byte in addresses for byte in range(obj.address + off, obj.address + off + size)):
                _fail('dynamic_byte_in_object_snapshot')
        expected = dict(zip(obj.fields, obj.expected))
        program.append(('object', (obj.address, obj.vtable_rva, obj.fields), expected,
                        sum(map(len, obj.expected)), 'fixed'))
    for rva, raw in recipe._modules:
        if any(byte in addresses for byte in range(recipe._base + rva, recipe._base + rva + len(raw))):
            _fail('dynamic_byte_in_module')
    # Derive only fields actually present as fixed, stable-roster-owned cold
    # ranges. A same class name alone cannot supply a missing S/T/D binding.
    identity_requests = []
    for row in roster:
        pair = []
        for off, key in ((0x28, 'traits'), (0x88, 'display')):
            address, expected = row['as3'] + off, struct.pack('<Q', row[key])
            candidates = [segment for segment in recipe._segments
                if segment.role == 'fixed' and segment.request[2] == row['slot']
                and segment.request[3] == row['as3'] and segment.request[0] <= address
                and address + 8 <= segment.request[0] + segment.request[1]
                and segment.expected[address-segment.request[0]:address-segment.request[0]+8] == expected]
            if not candidates:
                _fail('stable_roster_identity_field_not_classified:' + key)
            source = candidates[0].request
            pair.append(((address, 8, row['slot'], row['as3'], source[4]), expected))
        identity_requests.append(tuple(pair))
    requests = len(program) + len(dynamic) + recipe._text_refresh.request_count + 8
    byte_count = sum(row[3] for row in program) + sum(row[3] for row in dynamic)
    byte_count += recipe._text_refresh.byte_count + 64
    if not 1 <= requests <= MAX_REQUESTS or not 1 <= byte_count <= MAX_BYTES:
        _fail('compiled_budget_exceeded')
    return tuple(program), tuple(dynamic), by_name, tuple(identity_requests), requests, byte_count


def refresh_focus_children(recipe,session,context,*,emit=lambda row:None,clock=time.monotonic,utc_now=utc,_runtime_dependencies=None,_literal_metadata=None,_projection_attempt=None):
    """One new packet and ONE ModuleWatchReads, closed once by group finish.

    Source/host before+after are caller gates. A result remains research-only;
    gate failure requires discard+recipe retirement, never lease issuance.
    """
    record={'kind':'whole_current_focus_children_research','complete':False,
        'local_owner_check_policy':'typed_raw_identity_per_read_and_original_full_entry_end_v1',
        'projection_binding_verified':False,'selected_roster_input_route_equivalence_verified':False,
        'normal_focus_transition_supported':False,'current_observation_issued':False,
        'lease_issued':False,'product_eligible':False,'enabled':None,'activation_available':None,
        'atomic_snapshot':False,'aba_excluded':False,'object_lifetime':'unproven',
        'external_source_and_host_gates_verified':False,'caller_before_and_after_gates_required':True,
        'phase_seconds':{},'max_seconds':MAX_SECONDS}
    record.update(phase_cpu_seconds={},phase_perf_seconds={},source_validation=[],fixed_pipeline_groups=0,
                  fixed_pipeline_reads=0)
    started=last=None;perf_started=time.perf_counter();phase='arguments';focus=None;io=None;pendings=[];byte_count=0
    arrays={};active=None;moved={};batch_state=None;runtime_pending=None;runtime_samples={}
    options_local=local_sample=None
    runtime=_runtime_dependencies;literal=_literal_metadata;literal_run=None;projection_nonce=object()
    if literal is not None:
        from native.current_focus_literal_metadata import _LiteralMetadata,_LiteralRun
        record.update(kind='whole_current_focus_literal_metadata_research',literal_metadata_extension=True)
    if runtime is not None:
        from native.current_focus_runtime_dependencies import (_RuntimeDependencies,_transform,_subtract,
            _read_current,_late,_current_record,_old_anchor_guard,_guard_request,MAX_STRING,LATE_LOCKS_REQUEST)
    def diagnostic(stage):
        return _projection_attempt._span(stage) if _projection_attempt is not None else nullcontext()
    def full_source_check(stage):
        wall,cpu=time.perf_counter(),time.process_time();outcome='return'
        try:
            if literal is not None:literal._require_owner(session,context)
            elif runtime is not None:runtime._require_owner(session,context)
            else:recipe._require_owner(session,context)
        except BaseException:
            outcome='raise'
            raise
        finally:record['source_validation'].append({'stage':stage,'outcome':outcome,
            'wall_seconds':time.perf_counter()-wall,'cpu_seconds':time.process_time()-cpu})
    def deadline():
        nonlocal last
        now=clock()
        if (type(now) not in (float,int) or not math.isfinite(now) or
            type(started) not in (float,int) or not math.isfinite(started) or
            not 0<=now-started<MAX_SECONDS or last is not None and now<last):_fail('deadline_or_clock')
        last=now;return now
    @contextmanager
    def timed(name):
        nonlocal phase
        phase=name;begin=deadline();cpu=time.process_time();perf=time.perf_counter()
        try:yield
        finally:
            try:
                value=clock()-begin
                record['phase_seconds'][name]=value if math.isfinite(value) else None
            except Exception:record['phase_seconds'][name]=None
            record['phase_cpu_seconds'][name]=time.process_time()-cpu
            record['phase_perf_seconds'][name]=time.perf_counter()-perf
    try:
        started=clock();record['validation_started_at']=utc_now()
        with timed('plan'):
            if type(recipe) is not _IntegratedFocusChildrenRecipe:_fail('private_integrated_recipe_required')
            if runtime is not None and (type(runtime) is not _RuntimeDependencies or runtime._original is not recipe):_fail('runtime_composition_source_disagrees')
            if literal is not None and (type(literal) is not _LiteralMetadata or literal._runtime is not runtime or literal._original is not recipe):_fail('literal_composition_disagrees')
            full_source_check('entry')
            if _projection_attempt is not None:
                from native.current_focus_projection_fresh import _ProjectionAttempt
                if type(_projection_attempt) is not _ProjectionAttempt:_fail('private_projection_attempt_required')
                record['projection_diagnostics']=_projection_attempt._diagnostics
                _projection_attempt.enter(_PROJECTION_END_ISSUER,recipe,session,context,projection_nonce,started,runtime,literal)
            if session.packet_id is not None:_fail('previous_packet_incomplete')
            base=recipe._base_recipe
            bound_game=dict(session.game)
            if [p.index for p in recipe._children]!=list(range(len(base._roster))):_fail('all_roster_children_required')
            if any(p.recipe._fence is not recipe._fence or p.recipe._baseline_packet!=recipe._fence.baseline_packet_id
                   for p in recipe._children):_fail('children_source_fence_disagrees')
            proxy=SimpleNamespace(_roles=base._roles,_roster=base._roster,_base=base._base,
                _segments=recipe._segments,_objects=recipe._objects,_modules=recipe._modules,
                _text_refresh=base._text_refresh)
            program,dynamic,roles,identities,expected_count,_bytes=_plan(proxy)
            if runtime is not None:
                original_count=len(program);original_bytes=sum(r[3] for r in program)
                program=_transform(runtime,program)
                expected_count+=len(program)-original_count+5+len(runtime._field_keys)
                _bytes+=(sum(r[3] for r in program)-original_bytes+2*(40+MAX_STRING)
                         +8*len(runtime._field_keys)+LATE_LOCKS_REQUEST[1])
            if literal is not None:
                literal_run=_LiteralRun(literal,program);program=literal_run.program
                expected_count+=literal.owner_count;_bytes+=4*literal.owner_count
            dispatch_record=recipe._fence._hmenu_dispatch_record
            dispatch_entry=None
            if dispatch_record is not None:
                matches=tuple(row for row in program if row[:2]==dispatch_record[:2])
                if matches==(dispatch_record+('fixed',),):
                    dispatch_entry=matches[0]
            if _projection_attempt is not None and runtime is not None:
                _projection_attempt.program_checked(_PROJECTION_END_ISSUER,projection_nonce,runtime,program)
            forwards=[5+4*len(p.recipe._wrappers) for p in recipe._children]
            expected_count+=sum(3*n for n in forwards) # forward/reverse + final late reverse
            # Arrays can change within the explicit <=256-child bound. Reserve
            # worst-case bytes before begin, then charge ACTUAL every IO read.
            child_max_bytes=sum(3*(sum(k[1] for k in pending_recipe_keys(p.recipe))+4096)
                                for p in recipe._children)
            if _projection_attempt is not None:
                options_local=getattr(_projection_attempt.program,'_options_local',None)
                if options_local is not None:
                    from native.current_options_local_enabled import LOCAL_READS,_read_local,_late_local
                    expected_count+=LOCAL_READS;_bytes+=LOCAL_READS
            if dispatch_entry is not None:
                dispatch_bytes=dispatch_entry[3]
                if expected_count<MAX_REQUESTS and _bytes+child_max_bytes+dispatch_bytes<=MAX_BYTES:
                    expected_count+=1;_bytes+=dispatch_bytes
                else:
                    dispatch_entry=None
            if expected_count>MAX_REQUESTS or _bytes+child_max_bytes>MAX_BYTES:_fail('whole_budget_exceeded')
            reserved_count=expected_count
            base_actual_count=expected_count-(literal.owner_count if literal is not None else 0)
            if literal is not None:record.update(begin_reserved_max_commands=reserved_count,literal_worst_late_reads=literal.owner_count,literal_worst_late_bytes=4*literal.owner_count)
            protected=tuple(recipe._protected)+tuple((p.recipe._skin.display+0xd8,p.recipe._skin.display+0xe8)
                for p in recipe._children)
            if runtime is not None:protected=_subtract(protected,runtime)
        with timed('begin'):
            native_ms=math.ceil(MAX_SECONDS*1000)
            begin=session.begin(expected_count,native_ms);packet=session.packet_id
            if (type(packet) is not int or begin.get('packet_id')!=packet or begin.get('pending') is not True
                or begin.get('validated') is not False or begin.get('mapping_validation')!=PENDING
                or begin.get('max_commands')!=expected_count or type(begin.get('max_elapsed_ms')) is not int
                or begin.get('max_elapsed_ms')!=native_ms):_fail('begin_unverified')
            io=ModuleWatchReads(session,Limits(max_requests=expected_count,max_seconds=MAX_SECONDS),emit)
            record['packet_start']=begin
            if literal_run is not None:literal_run.bind(io,packet,context)
        original={'read':io.read,'module':io.module_read,'object':io.object_fields}
        def cheap_owner():
            if _projection_attempt is not None:_projection_attempt.check(critical=True)
            if (recipe._retired or recipe._fence.retired or recipe._io.count!=recipe._source_count
                or session is not recipe._io.session or context is not recipe._context
                or session.game!=bound_game or session.module_base!=base._base or session.build_id!=base._build
                or session.closed or session.connection_failed):_fail('cheap_owner_or_source_changed')
            if dispatch_entry is not None and recipe._fence._hmenu_dispatch_record is not dispatch_record:
                _fail('registered_dispatch_source_changed')
            if batch_state is None or not batch_state['dispatched']:
                _packet_accounting(io,packet)
            else:
                queued=getattr(session,'_pipelined',None)
                commands=getattr(session,'pending_commands',None)
                command_id=getattr(session,'command_id',None)
                if (type(commands) is not int or type(command_id) is not int or type(io.count) is not int
                    or commands!=io.count or command_id!=packet+commands or type(queued) is not deque
                    or tuple(queued)!=batch_state['lines'][batch_state['consumed']:]):
                    _fail('fixed_pipeline_accounting_disagrees')
        def request_guard(kind,args):
            if kind=='read':
                address,length,slot,owner,span=args;interval=(address,address+length)
                if runtime is not None:_guard_request(runtime,args,runtime_samples,runtime_pending,io.phase)
                if moved.get(slot)==owner:_fail('old_membership_anchor_reintroduced')
                is_array=(active is not None and active in arrays and
                    args==(arrays[active][0],arrays[active][1]-arrays[active][0],
                           recipe._children[active].recipe._skin.display+0xd8,arrays[active][0],
                           arrays[active][1]-arrays[active][0]))
                if not is_array and any(_overlap(interval,a) for a in arrays.values()):_fail('fresh_array_alias_with_other_read')
        def guarded(kind,args):
            nonlocal byte_count
            deadline()
            cheap_owner()
            size=args[1] if kind!='object' else sum(n for _,n in args[2])
            if io.count>=expected_count or byte_count+size>MAX_BYTES:_fail('whole_execution_budget_exceeded')
            request_guard(kind,args)
            if (dispatch_entry is not None and io.phase=='late_registered_dispatch'
                and (kind,args)==dispatch_entry[:2]):
                # Keep the original owned sample in the ledger. The repeated
                # native read can legally carry a different dispatch reader count.
                value=io.call(kind,list(args),lambda:session.read(*args))
            else:
                value=original[kind](*args)
            if batch_state is not None and batch_state['dispatched']:batch_state['consumed']+=1
            byte_count+=size;deadline();cheap_owner()
            if kind=='read' and active is not None:
                skin=recipe._children[active].recipe._skin
                if args[0:2]==(skin.display+0xd8,16) and args[3]==skin.display:
                    array,count=struct.unpack('<QQ',value);interval=(array,array+count*16)
                    if count>256 or count and (not array or array%8) or interval[1]>=1<<47:_fail('fresh_array_bounds')
                    if count and (any(_overlap(interval,r) for r in protected)
                        or any(i!=active and _overlap(interval,r) for i,r in arrays.items())):_fail('fresh_children_array_alias')
                    if active in arrays and arrays[active]!=interval:_fail('children_header_changed')
                    arrays[active]=interval
            return value
        io.read=lambda *args:guarded('read',args)
        io.module_read=lambda *args:guarded('module',args)
        io.object_fields=lambda *args:guarded('object',args)
        with timed('all_children'):
            for partition in recipe._children:
                active=partition.index;io.phase='children:'+str(active)
                pending=_read_current_children(partition.recipe,io,context=context,
                    max_reads=2*forwards[active],max_seconds=MAX_SECONDS,_clock=clock)
                pendings.append(pending);moved.update(dict(pending.moved_old_slots))
            active=None
        values={name:bytearray(role.size) for name,role in roles.items()};observed={name:{} for name in roles}
        sampled=[]
        with timed('remaining_fixed_and_focus'):
            io.phase='remaining_fixed_and_focus'
            # Pipeline ONLY the already-classified fixed-stage program. Each
            # response still goes through the same IO and ordinary decoder.
            def consume(row):
                kind,args,expected,size,role=row
                value={'read':io.read,'module':io.module_read,'object':io.object_fields}[kind](*args)
                if role=='literal_header_opaque4':
                    literal_run.observe(args,value)
                elif role in ('runtime_input_pointer','runtime_locks'):
                    if role in runtime_samples and runtime_samples[role]!=value:_fail('runtime_alias_changed')
                    runtime_samples[role]=value
                elif role=='fixed':
                    same=same_dispatch_record(expected,value) if row is dispatch_entry else value==expected
                    if not same:_fail('fixed_dependency_changed')
                else:
                    definition=roles[role]
                    for off,byte in enumerate(value):
                        index=args[0]+off-definition.address
                        if index in observed[role] and observed[role][index]!=byte:_fail('focus_alias_disagrees')
                        observed[role][index]=byte;values[role][index]=byte
                    sampled.append((args,value))
            pipeline=getattr(session,'pipeline_reads',None)
            encoders={'read':getattr(session,'_read_line',None),'module':getattr(session,'_module_line',None),
                      'object':getattr(session,'_object_line',None)}
            window=getattr(session,'max_pipeline_reads',0)
            enabled=(callable(pipeline) and type(window) is int and window>=2
                     and all(callable(e) for e in encoders.values()))
            width=min(window,128) if enabled else 1
            for offset in range(0,len(program),width):
                group=program[offset:offset+width]
                deadline();cheap_owner()
                if io.count+len(group)>expected_count or byte_count+sum(r[3] for r in group)>MAX_BYTES:
                    _fail('fixed_pipeline_dispatch_budget')
                for kind,args,_,_,_ in group:request_guard(kind,args)
                if len(group)<2 or not enabled:
                    for row in group:consume(row)
                    continue
                encoded=tuple(encoders[kind](*args) for kind,args,_,_,_ in group)
                deadline();cheap_owner()
                batch_state={'lines':encoded,'consumed':0,'dispatched':False}
                try:
                    with pipeline(tuple((kind,args) for kind,args,_,_,_ in group)) as dispatched:
                        if type(dispatched) is not bool:_fail('fixed_pipeline_dispatch_flag_invalid')
                        batch_state['dispatched']=dispatched
                        if dispatched:
                            record['fixed_pipeline_groups']+=1;record['fixed_pipeline_reads']+=len(group)
                            emit({'event':'dispatched','kind':'pipeline','phase':io.phase,
                                'first_command_id_expected':session.command_id+1,'request_count':len(group)})
                        for row in group:consume(row)
                        if dispatched and batch_state['consumed']!=len(group):_fail('fixed_pipeline_group_incomplete')
                finally:batch_state=None
                deadline();cheap_owner()
        if literal_run is not None:
            changed_count=literal_run.finalize();expected_count=base_actual_count+changed_count
            if expected_count>reserved_count:_fail('literal_observed_count_exceeds_reserve')
            record['literal_observed_expected_commands']=expected_count
        if runtime is not None:
            with timed('current_runtime_dependencies'):
                io.phase='current_runtime_dependencies'
                runtime_pending=_read_current(runtime,io,runtime_samples,protected,arrays)
        pointer,=struct.unpack('<Q',values['current_focus']);index,=struct.unpack('<i',values['focused_index'])
        bits=[values['onehot:'+str(i)][0] for i in range(len(base._roster))]
        if (not 0<=index<len(bits) or any(b not in (0,1) for b in bits)
            or bits!=[int(i==index) for i in range(len(bits))] or pointer!=base._roster[index]['as3']):_fail('focus_index_onehot_disagrees')
        selected=base._roster[index];focus_slot=roles['current_focus'].address
        bindings=[]
        for args,expected in identities[index]:
            bindings.extend(((args,expected),((args[0],args[1],focus_slot,selected['as3'],args[4]),expected)))
        def bind():
            for key,expected in bindings:
                if io.read(*key)!=expected:_fail('selected_identity_changed')
        with timed('selected_binding'):
            io.phase='selected_binding';bind()
            if options_local is not None:
                io.phase='selected_local_enabled'
                local_sample=_read_local(options_local,_projection_attempt,projection_nonce,io,packet,index)
        with timed('all_text'):
            io.phase='all_text';texts=base._text_refresh.verify(io.read)
        with timed('late_children_focus_binding'):
            for partition,pending,n in reversed(tuple(zip(recipe._children,pendings,forwards))):
                active=partition.index;io.phase='final_children:'+str(active)
                if len(pending.dependencies)!=n*2 or pending.dependencies[n:]!=tuple(reversed(pending.dependencies[:n])):
                    _fail('children_dependency_reverse_shape')
                for key,expected in reversed(pending.dependencies[:n]):
                    if io.read(*key)!=expected:_fail('late_children_bytes_changed')
            active=None;io.phase='final_focus'
            for key,expected in reversed(sampled):
                if io.read(*key)!=expected:_fail('late_focus_changed')
            bind()
            if local_sample is not None:
                io.phase='late_selected_local_enabled';_late_local(local_sample)
        if runtime is not None:
            with timed('late_runtime_dependencies'):
                io.phase='late_runtime_dependencies';_late(runtime,io,runtime_pending)
        if literal_run is not None:
            with timed('late_literal_opaque'):
                io.phase='late_literal_opaque';literal_run.late(io)
        if dispatch_entry is not None:
            with timed('late_registered_dispatch'):
                io.phase='late_registered_dispatch'
                _,key,expected,_,_=dispatch_entry
                if not same_dispatch_record(expected,io.read(*key)):
                    _fail('late_registered_dispatch_changed')
        with timed('single_native_end'):
            if runtime is not None:_old_anchor_guard(runtime,io,runtime_pending['node_key'][0],runtime_pending['chars_key'][0])
            with diagnostic('before_native_source'):
                full_source_check('before_end')
            if io.count!=expected_count:_fail('whole_completed_count_disagrees')
            with diagnostic('native_finish'):
                group=_finish_children_packets(tuple(pendings),io,context=context,max_age=MAX_SECONDS)
            with diagnostic('after_native_source_and_deadline'):
                full_source_check('after_end');deadline()
            if runtime is not None:_old_anchor_guard(runtime,io,runtime_pending['node_key'][0],runtime_pending['chars_key'][0])
            end=group['native_end']
            if (end.get('mapping_validation')!=ENDED or end.get('anchor_validation')!='per_request_and_end'
                or end.get('atomic_snapshot') is not False or end.get('aba_excluded') is not False):_fail('whole_native_end_unverified')
        focus=ResearchFocus(pointer,selected['traits'],selected['display'],selected['slot'],focus_slot,index,len(bits))
        record.update(complete=True,focus={name:getattr(focus,name) for name in focus.__dataclass_fields__},
            children_group=group,all_remaining_fixed_bytes_equal=True,all_text_values_and_raw_rereads_equal=True,
            final_focus_and_children_rereads_equal=True,selected_current_stable_and_named_identity_checked=True,
            fresh_alias_guard_verified=True,original_text_field_count=len(texts),single_actual_native_end=True,
            request_count=io.count,expected_request_count=expected_count,checked_bytes=byte_count,
            validation_completed_at=utc_now(),validation_completed_monotonic=last)
        if runtime is not None:
            record['current_runtime_dependencies']=_current_record(runtime_pending)
            record['runtime_dependency_roles_verified']=True
            record['all_remaining_fixed_bytes_equal']=True
        if literal_run is not None:
            record.pop('all_remaining_fixed_bytes_equal',None)
            record.update(all_fixed_bytes_after_literal_classification_equal=True,
                fixed_byte_scope='after_runtime_and_literal_opaque4_source_classification',
                current_literal_metadata=literal_run.record(end))
        if dispatch_entry is not None:
            record.pop('all_remaining_fixed_bytes_equal',None)
            record.pop('all_fixed_bytes_after_literal_classification_equal',None)
            record['registered_dispatch_record_rechecked']=True
            record['fixed_byte_scope']=(
                'after_runtime_literal_and_registered_dispatch_source_classification' if literal_run is not None
                else 'after_registered_dispatch_source_classification')
        deadline()
        if _projection_attempt is not None:
            _projection_attempt._diagnostic_verbose=True
            with timed('selected_projection_callback'):
                completed=last
                runtime_proof=literal_proof=None
                if runtime is not None:
                    from native.current_runtime_projection import _seal_runtime_proof
                    with _projection_attempt._span('runtime_proof_seal'):
                        runtime_proof=_seal_runtime_proof(_PROJECTION_END_ISSUER,_projection_attempt,projection_nonce,
                            runtime,io,packet,end,runtime_pending,completed)
                if literal is not None:
                    from native.current_literal_projection import _seal_literal_proof
                    with _projection_attempt._span('literal_proof_seal'):
                        literal_proof=_seal_literal_proof(_PROJECTION_END_ISSUER,_projection_attempt,projection_nonce,
                            literal,io,packet,end,literal_run,completed,runtime_proof=runtime_proof)
                with _projection_attempt._span('endpoint'):
                    _projection_attempt.endpoint(_PROJECTION_END_ISSUER,projection_nonce,io,packet,group,focus,
                        runtime_proof=runtime_proof,literal_proof=literal_proof,
                        **({'local_sample':local_sample} if options_local is not None else {}))
                with _projection_attempt._span('after_projection_source_and_deadline'):
                    full_source_check('after_projection_callback');deadline()
                with _projection_attempt._span('final_seal'):
                    _projection_attempt.seal(_PROJECTION_END_ISSUER,projection_nonce)
            deadline()
    except BaseException as error:
        if _projection_attempt is not None:
            from native.current_focus_projection_fresh import _ProjectionAttempt
            if type(_projection_attempt) is _ProjectionAttempt:_projection_attempt.abort()
        if type(recipe) is _IntegratedFocusChildrenRecipe:recipe.retire()
        if runtime is not None and type(runtime) is _RuntimeDependencies and runtime._original is recipe:runtime.retire()
        if literal is not None and type(literal) is _LiteralMetadata and literal._original is recipe:literal.retire()
        focus=None
        record.update(complete=False,error={'phase':phase,'type':type(error).__name__,'message':str(error)},
            request_count=io.count if io is not None else 0,checked_bytes=byte_count)
        for key in ('focus','children_group','all_remaining_fixed_bytes_equal','all_text_values_and_raw_rereads_equal',
                    'final_focus_and_children_rereads_equal','selected_current_stable_and_named_identity_checked',
                    'fresh_alias_guard_verified','original_text_field_count','single_actual_native_end',
                    'validation_completed_at','validation_completed_monotonic',
                    'current_runtime_dependencies','runtime_dependency_roles_verified',
                    'current_literal_metadata','all_fixed_bytes_after_literal_classification_equal','fixed_byte_scope',
                    'registered_dispatch_record_rechecked'):record.pop(key,None)
        if not isinstance(error,Exception):raise
    record['last_successful_elapsed_seconds']=last-started if last is not None and started is not None else None
    try:
        elapsed=clock()-started
        record['elapsed_seconds']=elapsed if math.isfinite(elapsed) and elapsed>=0 else None
    except Exception:record['elapsed_seconds']=None
    record['elapsed_perf_seconds']=time.perf_counter()-perf_started
    record['plan_retired']=type(recipe) is _IntegratedFocusChildrenRecipe and recipe._retired
    record['collector_cleanup_required']=session.packet_id is not None or getattr(session,'connection_failed',False)
    return FocusChildrenResult(record['complete'],focus,json.dumps(record,ensure_ascii=False,allow_nan=False))


def pending_recipe_keys(recipe):
    """Maximal forward fixed overhead, excluding the variable full array."""
    # Three skin fields, primary header, three fields per wrapper and parent
    # alias headers. The runtime count is independent of the sibling count.
    return tuple((0,n) for n in (8,8,4,16))+tuple((0,n) for _ in recipe._wrappers for n in (8,8,4,16))
