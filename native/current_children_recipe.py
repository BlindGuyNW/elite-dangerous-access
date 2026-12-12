"""Private research: one named skin's current owned children relation.

Host still proves the original name/type/parent semantics, full fixed program,
text, selected route, source pins and host gates. No loader or product output.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import math
import struct
import time

from elite_access.product_provider import ProductContext
from native.as3_catalog import BUILD_ID
from native.current_menu_probe import VT, identity_key
from native.current_read_fence import CurrentReadFence
from native.module_watch import ModuleWatchReads

_ISSUER = object()
_MARKER = 'packet_observed_pages_initial_ranges_and_end_v3'
_FIELDS = ((0, 8), (0x38, 8), (0x6a, 4))


class ChildrenUnsupported(ValueError):
    def __init__(self, reason, unclassified=()):
        self.reason, self.unclassified = reason, tuple(deepcopy(tuple(unclassified)))
        super().__init__('current_children_' + reason)


def _fail(reason, unclassified=()):
    raise ChildrenUnsupported(reason, unclassified)


def _address(value):
    if type(value) is not int or not 0 < value < 1 << 47 or value % 8:
        _fail('address_invalid')
    return value


@dataclass(frozen=True)
class _NamedSkin:
    display: int
    owner_slot: int


@dataclass(frozen=True)
class _RequiredWrapper:
    role: str
    display: int


@dataclass(frozen=True)
class _KeyRole:
    old_request: tuple
    role: str
    wrapper: str | None
    expected: bytes


def _node_requests(display, slot):
    return tuple((display + offset, size, slot, display, 0xe8) for offset, size in _FIELDS)


def _parse_node(raws, base, *, parent=None):
    if (struct.unpack('<Q', raws[0])[0] != base + VT['container'] or
            not int.from_bytes(raws[2][:2], 'little') & 0x4000):
        _fail('node_type_or_visibility')
    if parent is not None and struct.unpack('<Q', raws[1])[0] != parent:
        _fail('wrapper_parent_disagrees')


def _array_header(raw):
    array, count = struct.unpack('<2Q', raw)
    if count > 256 or count and (not array or array & 7) or array >= 1 << 47:
        _fail('array_header_invalid')
    return array, count


def _members(array, count, raw):
    if len(raw) != count * 16:
        _fail('array_size_disagrees')
    children = [int.from_bytes(raw[i * 16:i * 16 + 8], 'little') for i in range(count)]
    if any(not child or child & 7 or child >= 1 << 47 for child in children) or len(set(children)) != count:
        _fail('children_null_tagged_or_duplicate')
    return {child: array + index * 16 for index, child in enumerate(children)}


def _program(io, fence):
    excluded = fence.text_refresh.dynamic_keys if fence.text_refresh else frozenset()
    heap, objects, modules = CurrentReadFence._compile(io, excluded=excluded)
    current = (tuple(('module', (rva, len(raw)), raw, len(raw)) for rva, raw in modules)
        + tuple(('read', row.request, row.expected, len(row.expected)) for row in heap)
        + tuple(('object', (row.address, row.vtable_rva, row.fields), dict(zip(row.fields,row.expected)),
                 sum(map(len,row.expected))) for row in objects))
    if current != fence._requests or (fence.text_refresh is not None and
            dict(fence.text_refresh.baseline_saved) != io.saved):
        _fail('cold_ledger_changed_after_fence')


class _ChildrenRecipe:
    def __init__(self, issuer, *, session, context, skin, wrappers, roles, fixed, packet, fence):
        if issuer is not _ISSUER: _fail('private_issuer_required')
        self._session, self._context = session, context
        self._identity, self._base, self._build = identity_key(session.game), session.module_base, session.build_id
        self._skin, self._wrappers, self._roles, self._fixed = skin, wrappers, roles, fixed
        self._baseline_packet, self._retired = packet, False
        self._fence = fence

    def _require_owner(self, session, context):
        if (self._retired or self._fence.retired or session is not self._session or context is not self._context or
                identity_key(session.game) != self._identity or session.module_base != self._base or
                session.build_id != self._build or session.closed or session.connection_failed):
            _fail('recipe_owner_changed_or_retired')

    def retire(self): self._retired = True

    def to_record(self):
        return {'kind':'owned_named_skin_children_recipe_research','product_eligible':False,
            'current_observation_issued':False,'host_original_name_type_parent_proof_required':True,
            'delegated_roles_complete':True,'unclassified':[],
            'known_key_count':len(self._roles),'roles':[{'old_request':list(r.old_request),
            'role':r.role,'wrapper':r.wrapper,'cold_sha256':hashlib.sha256(r.expected).hexdigest()}
            for r in self._roles], 'array_contract':'fresh_owned_full_array_with_reverse_recheck',
            'sibling_semantics_verified':False,'projection_binding_verified':False}


def _compile_owned_children(io, *, result, fence, context, skin, wrappers, known_keys, _shared_source=None):
    """Host supplies typed named relations, never a JSON observation authority.

    known_keys is the complete caller-designated partition delegated here; all
    other cold dependencies remain the caller's exact program. Unsupported keys
    are returned together. Compiling does not call or open a collector.
    """
    session = getattr(io,'session',None)
    if (type(io) is not ModuleWatchReads or type(fence) is not CurrentReadFence or
            type(result) is not dict or result.get('kind') != 'addressless_registered_ui_research' or result.get('complete') is not True or
            result.get('request_count') != io.count or result.get('build_id') != BUILD_ID or
            result.get('candidate_count') != 1 or result.get('product_eligible') is not False or
            type(context) is not ProductContext or fence.session is not session or
            type(skin) is not _NamedSkin or type(wrappers) is not tuple or
            not 1 <= len(wrappers) <= 2 or any(type(w) is not _RequiredWrapper for w in wrappers) or
            {w.role for w in wrappers} not in ({'label'},{'label','description'}) or
            len({w.display for w in wrappers}) != len(wrappers) or
            type(known_keys) is not tuple or any(type(k) is not tuple or len(k)!=5 or
                any(type(v) is not int for v in k) for k in known_keys) or
            len(set(known_keys)) != len(known_keys) or
            session.packet_id is not None or fence.retired or session.closed or session.connection_failed or
            session.build_id != BUILD_ID or fence.identity != identity_key(session.game) or
            fence.base != session.module_base or context.build_id != BUILD_ID or
            type(context.generation) is not int or context.generation <= 0 or
            (context.pid,context.creation,context.executable) !=
            (session.game['pid'],session.game['creation'],session.game['path'])):
        _fail('actual_completed_cold_required')
    end=result.get('packet_end',{})
    if (type(end) is not dict or type(end.get('packet_id')) is not int or
            end.get('packet_id') != fence.baseline_packet_id or end.get('validated') is not True or
            end.get('pending') is not False or end.get('mapping_validation') != _MARKER or
            end.get('identity_and_file_verified_at_end') is not True or
            type(end.get('pid')) is not int or end.get('pid') != context.pid or
            str(end.get('creation_filetime')) != str(context.creation) or end.get('build_id') != BUILD_ID or
            identity_key(result.get('game')) != identity_key(session.game) or
            result.get('session_id') != context.session_id):
        _fail('cold_native_end_unverified')
    _address(skin.display); _address(skin.owner_slot)
    for w in wrappers: _address(w.display)
    if skin.display in {w.display for w in wrappers}: _fail('skin_wrapper_alias')
    if _shared_source is None:
        _program(io,fence)
    else:
        from native.current_cold_source_guard import _ColdSourceGuard
        if type(_shared_source) is not _ColdSourceGuard:
            _fail('exact_shared_cold_source_required')
        _shared_source.require(io,fence)
    def cold(key):
        raw = io.saved.get(key)
        if type(raw) is not bytes or len(raw) != key[1]: _fail('cold_owned_read_missing',[key])
        return raw
    skin_requests = _node_requests(skin.display,skin.owner_slot)
    skin_raws = tuple(cold(k) for k in skin_requests)
    _parse_node(skin_raws,session.module_base)
    header_keys = tuple(k for k in io.saved if k[0:2] == (skin.display+0xd8,16)
                        and k[3:] == (skin.display,0xe8))
    permitted_aliases = {skin.owner_slot} | {w.display+0x38 for w in wrappers}
    if not header_keys or any(k[2] not in permitted_aliases for k in header_keys):
        _fail('header_owner_not_explained')
    header = cold(header_keys[0])
    if any(cold(k) != header for k in header_keys): _fail('cold_headers_disagree')
    array,count = _array_header(header)
    array_key = (array,count*16,skin.display+0xd8,array,count*16)
    array_raw = cold(array_key) if count else b''
    members = _members(array,count,array_raw)
    permitted = {k:('skin_fixed',None,cold(k)) for k in skin_requests}
    permitted.update({k:('children_header',None,cold(k)) for k in header_keys})
    if count: permitted[array_key] = ('children_array',None,array_raw)
    fixed = [('skin',skin_raws)]
    for wrapper in wrappers:
        if wrapper.display not in members: _fail('required_wrapper_missing')
        keys = _node_requests(wrapper.display,members[wrapper.display])
        raws = tuple(cold(k) for k in keys)
        _parse_node(raws,session.module_base,parent=skin.display)
        fixed.append((wrapper.role,raws))
        for key,raw in zip(keys,raws): permitted[key] = ('member_fixed',wrapper.role,raw)
    unknown = [k for k in known_keys if k not in permitted]
    missing = [k for k in permitted if k not in known_keys]
    if unknown or missing:
        _fail('role_classification_incomplete',[{'request':list(k),'reason':'unclassified' if k in unknown else 'delegated_key_missing'}
                                                for k in (*unknown,*missing)])
    return _ChildrenRecipe(_ISSUER,session=session,context=context,skin=skin,wrappers=wrappers,
        roles=tuple(_KeyRole(k,*permitted[k]) for k in known_keys),fixed=tuple(fixed),packet=fence.baseline_packet_id,fence=fence)


class _PendingChildren:
    def __init__(self, issuer, recipe, io, packet, started, clock, dependencies, mappings, records, moved_old_slots=None):
        if issuer is not _ISSUER: _fail('private_issuer_required')
        self.recipe,self.io,self.packet,self.started,self.clock = recipe,io,packet,started,clock
        self.dependencies,self.mappings,self.records = dependencies,mappings,records
        self.moved_old_slots = tuple((moved_old_slots or {}).items())
        self.consumed = False

    def to_record(self):
        return {'complete':False,'state':'pending_native_end','native_packet_id':self.packet,
                'product_eligible':False,'projection_binding_verified':False,'current_observation_issued':False}


def _packet_accounting(io, packet, *, ended=False):
    """All ordinary native commands in this packet must use this one IO.

    Native counters cover read/module/object calls, including calls made through
    another IO or directly through session APIs. Raw pipe/private attribute
    tampering is outside the trusted-interpreter contract.
    """
    session=io.session
    commands=getattr(session,'pending_commands',None)
    command_id=getattr(session,'command_id',None)
    if (type(commands) is not int or type(command_id) is not int or type(io.count) is not int or
            commands != io.count or command_id != packet+commands+int(ended) or
            getattr(session,'_pipelined',None) is not None):
        _fail('packet_io_accounting_disagrees')


def _check_moved_anchors(io, moved_old_slots):
    moves=dict(moved_old_slots)
    old=[key for key in io.saved if moves.get(key[2])==key[3]]
    if old: _fail('old_membership_anchor_already_registered',[list(key) for key in old])


def _read_current_children(recipe, io, *, context, max_reads=3000, max_seconds=3, _clock=time.monotonic, _packet_owner_guard=None):
    if (type(recipe) is not _ChildrenRecipe or type(io) is not ModuleWatchReads or
            type(max_reads) is not int or not 1 <= max_reads <= 3000 or
            type(max_seconds) not in (int,float) or not math.isfinite(max_seconds) or not 0 < max_seconds <= 3):
        _fail('fresh_arguments_invalid')
    if _packet_owner_guard is not None and type(_packet_owner_guard)is not _PacketOwnerGuard:_fail('packet_owner_guard_type')
    if _packet_owner_guard is None:recipe._require_owner(io.session,context)
    else:_packet_owner_guard.require(recipe,io,context)
    packet = io.session.packet_id
    if (type(packet) is not int or packet <= 0 or packet == recipe._baseline_packet or
            io.phase == 'discovery' or io.limits.max_requests > 12000 or io.limits.max_seconds > 20):
        _fail('fresh_uncached_packet_required')
    started, dependencies, phase = _clock(), [], io.phase
    def check():
        if _packet_owner_guard is None:recipe._require_owner(io.session,context)
        else:_packet_owner_guard.require(recipe,io,context)
        if io.session.packet_id != packet: _fail('packet_changed')
        _packet_accounting(io,packet)
        if io.phase != phase or io.phase == 'discovery': _fail('uncached_phase_changed')
        elapsed = _clock()-started
        if not math.isfinite(elapsed) or not 0 <= elapsed < max_seconds: _fail('read_deadline')
    def read(key,expected=None):
        check()
        if len(dependencies) >= max_reads: _fail('read_budget')
        raw = io.read(*key)
        check()
        if type(raw) is not bytes or len(raw) != key[1]: _fail('short_or_nonbytes_read')
        if expected is not None and raw != expected: _fail('fixed_or_reverse_bytes_changed')
        dependencies.append((key,raw))
        return raw
    try:
        skin = recipe._skin; fixed = dict(recipe._fixed)
        for key,raw in zip(_node_requests(skin.display,skin.owner_slot),fixed['skin']): read(key,raw)
        header_key = (skin.display+0xd8,16,skin.owner_slot,skin.display,0xe8)
        array,count = _array_header(read(header_key))
        array_key = (array,count*16,skin.display+0xd8,array,count*16)
        raw_array = read(array_key) if count else b''
        members = _members(array,count,raw_array)
        moved_old_slots = {r.old_request[2]:r.old_request[3] for r in recipe._roles
            if r.role=='member_fixed' and members.get(r.old_request[3]) != r.old_request[2]}
        _check_moved_anchors(io,moved_old_slots.items())
        by_role, records, alias_headers = {}, [], {}
        for wrapper in recipe._wrappers:
            if wrapper.display not in members: _fail('required_wrapper_missing')
            keys = _node_requests(wrapper.display,members[wrapper.display])
            raws = tuple(read(k,expected) for k,expected in zip(keys,fixed[wrapper.role]))
            _parse_node(raws,recipe._base,parent=skin.display)
            by_role[wrapper.role] = keys
            records.append({'role':wrapper.role,'display':hex(wrapper.display),'current_owner_slot':hex(members[wrapper.display])})
        # The original ascend also anchors each wrapper.parent -> skin at native
        # end. A raw parent-value comparison alone would lose that guarantee.
        for wrapper in recipe._wrappers:
            key=(skin.display+0xd8,16,wrapper.display+0x38,skin.display,0xe8)
            read(key,struct.pack('<2Q',array,count))
            alias_headers[wrapper.display+0x38]=key
        mappings=[]
        for role in recipe._roles:
            if role.role == 'children_header':
                key=header_key if role.old_request[2]==skin.owner_slot else alias_headers[role.old_request[2]]
            elif role.role == 'children_array': key=array_key
            elif role.role == 'skin_fixed': key=role.old_request
            else:
                key=next(k for k in by_role[role.wrapper] if k[0] == role.old_request[0] and k[1] == role.old_request[1])
            current_raw=next(raw for request,raw in dependencies if request==key)
            mappings.append({'old_request':list(role.old_request),'current_request':list(key),'role':role.role,
                             'cold_raw_sha256':hashlib.sha256(role.expected).hexdigest(),
                             'current_raw_sha256':hashlib.sha256(current_raw).hexdigest(),
                             'owner_slot_unchanged':key[2]==role.old_request[2]})
        first=tuple(dependencies)
        for key,expected in reversed(first): read(key,expected)
        _check_moved_anchors(io,moved_old_slots.items())
        values=(_ISSUER,recipe,io,packet,started,_clock,tuple(dependencies),tuple(mappings),tuple(records),moved_old_slots)
        if _packet_owner_guard is None:return _PendingChildren(*values)
        return _PacketOwnedPendingChildren(*values,guard=_packet_owner_guard,context=context)
    except BaseException:
        recipe.retire()
        raise


def _finish_children_packet(pending, io, *, context, max_age=.75):
    """Compatibility wrapper: same single-child record and rejection policy."""
    return _finish_children_packets((pending,),io,context=context,max_age=max_age)['children'][0]


def _finish_children_packets(pendings, io, *, context, max_age=.75):
    """Consume one whole-IO group and call its retained native end exactly once.

    Structural preflight rejection leaves every pending/recipe untouched, as
    the original single function did. Once preflight passes all are consumed;
    every subsequent failure retires ALL recipes, never partial publication.
    Cleanup of any unfinished/failed session is still the host worker's job.
    """
    if (type(pendings) is not tuple or not pendings or len({id(p) for p in pendings})!=len(pendings) or
            any(type(p) not in (_PendingChildren,_PacketOwnedPendingChildren) or p.io is not io or p.consumed for p in pendings) or
            type(max_age) not in (int,float) or not math.isfinite(max_age) or not 0 < max_age <= 3):
        _fail('pending_or_age_invalid')
    for pending in pendings:pending.consumed=True
    try:
        packet=pendings[0].packet
        def ownership():
            for pending in pendings:
                guard=getattr(pending,'_packet_owner_guard',None)
                frame=getattr(pending,'_owner_guard_snapshot',None)
                if type(pending)is _PacketOwnedPendingChildren:
                    if (type(guard)is not _PacketOwnerGuard or type(frame)is not tuple or len(frame)!=6
                        or frame[0] is not guard or frame[1] is not pending or frame[2] is not pending.recipe
                        or frame[3] is not io or frame[4] is not context or type(frame[5])is not int
                        or type(pending.packet)is not int or frame[5]!=pending.packet
                        or type(getattr(pending,'_local_owner_policy',None))is not str
                        or pending._local_owner_policy!=_PACKET_OWNER_POLICY):_fail('packet_owner_pending_enrollment_changed')
                    guard.require(pending.recipe,io,context,ended=io.session.packet_id is None)
                elif guard is not None or frame is not None or hasattr(pending,'_local_owner_policy'):
                    _fail('packet_owner_policy_type_changed')
                pending.recipe._require_owner(io.session,context)
                if pending.packet!=packet:_fail('group_packet_disagrees')
                _check_moved_anchors(io,pending.moved_old_slots)
        def age():
            for pending in pendings:
                elapsed=pending.clock()-pending.started
                if not math.isfinite(elapsed) or not 0 <= elapsed <= max_age:_fail('receipt_expired')
        ownership()
        if io.session.packet_id!=packet:_fail('end_packet_changed')
        _packet_accounting(io,packet)
        expected_commands=io.count
        age(); end=io.session.end(); age()
        ownership()
        _packet_accounting(io,packet,ended=True)
        recipe=pendings[0].recipe
        if (type(end) is not dict or io.session.packet_id is not None or type(end.get('packet_id')) is not int or
                end.get('packet_id') != packet or
                end.get('validated') is not True or end.get('pending') is not False or
                end.get('mapping_validation') != _MARKER or
                end.get('identity_and_file_verified_at_end') is not True or
                type(end.get('pid')) is not int or end.get('pid') != recipe._identity[0] or
                str(end.get('creation_filetime')) != str(recipe._identity[1]) or end.get('build_id') != recipe._build or
                type(end.get('commands')) is not int or end.get('commands') != expected_commands or
                end.get('first_command_id') != packet+1 or
                end.get('last_command_id') != packet+expected_commands):
            _fail('native_end_unverified')
        def record(pending):return {'local_owner_policy':getattr(pending,'_local_owner_policy','original_per_check_resolved_path'), 'complete':True,'kind':'current_owned_named_skin_children_research',
            'native_packet_id':pending.packet,'native_end':deepcopy(end),
            'owned_dependency_reads':len(pending.dependencies),'current_wrappers':deepcopy(list(pending.records)),
            'known_key_mapping':deepcopy(list(pending.mappings)),
            'dependencies':[{'request':list(key),'raw_sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
                             for key,raw in pending.dependencies],
            'product_eligible':False,'projection_binding_verified':False,'current_observation_issued':False,
            'sibling_semantics_verified':False,'enabled':None,'activation_available':None,
            'single_io_packet_accounting_verified':True,
            'host_remaining_fixed_text_route_source_gates_required':True}
        children=tuple(record(p) for p in pendings)
        for child,pending in zip(children,pendings):
            if type(pending)is _PendingChildren:child.pop('local_owner_policy')
        return {'complete':True,'kind':'current_owned_named_skin_children_group_research',
            'native_packet_id':packet,'native_end':deepcopy(end),'children':children,
            'all_pending_consumed':True,'single_io_packet_accounting_verified':True,
            'product_eligible':False,'projection_binding_verified':False,'current_observation_issued':False,
            'lease_issued':False,'enabled':None,'activation_available':None}
    except BaseException:
        for pending in pendings:pending.recipe.retire()
        raise


class _PacketOwnedPendingChildren(_PendingChildren):
    __slots__=('_packet_owner_guard','_owner_guard_snapshot','_local_owner_policy')
    def __init__(self,*args,guard,context):
        super().__init__(*args)
        if type(guard)is not _PacketOwnerGuard:_fail('packet_owner_guard_type')
        self._packet_owner_guard=guard
        self._owner_guard_snapshot=(guard,self,self.recipe,self.io,context,self.packet)
        self._local_owner_policy=_PACKET_OWNER_POLICY


_PACKET_OWNER_ISSUER=object()
_PACKET_OWNER_POLICY='typed_raw_identity_per_read_and_original_full_entry_end_v1'

def _raw_packet_identity(game):
    if (type(game)is not dict or type(game.get('pid'))is not int or game['pid']<=0
        or type(game.get('creation'))is not int or game['creation']<=0 or type(game.get('path'))is not str):
        _fail('packet_owner_raw_identity_type')
    return game['pid'],game['creation'],game['path']

def _packet_context_fields(context):
    if type(context)is not ProductContext:_fail('packet_owner_context_type')
    values=(context.build_id,context.session_id,context.generation,context.pid,context.creation,context.executable)
    if any(type(value)is not wanted for value,wanted in zip(values,(str,str,int,int,int,str))):
        _fail('packet_owner_context_field_type')
    return values

class _PacketOwnerGuard:
    """One exact IO/packet local owner policy; not a native proof or loader.

    Filesystem alias normalization is done by the original full owner check at
    bind and by the unchanged finish coordinator before/after native end. A
    transient filesystem alias change that reverts between those boundaries is
    not promised to be detected. Native response/end identity checks remain.
    """
    def __init__(self,issuer,recipe,io,context):
        if issuer is not _PACKET_OWNER_ISSUER:_fail('private_packet_owner_issuer')
        if type(recipe)is not _ChildrenRecipe or type(io)is not ModuleWatchReads:_fail('packet_owner_exact_types')
        session=io.session
        identity=recipe._identity
        source=(recipe._session,recipe._context,recipe._fence,identity,recipe._baseline_packet,recipe._base,recipe._build)
        raw=_raw_packet_identity(session.game);fields=_packet_context_fields(context);packet=session.packet_id
        if (type(identity)is not tuple or len(identity)!=3 or type(identity[0])is not int
            or type(identity[1])is not int or type(identity[2])is not str
            or type(recipe._base)is not int or type(recipe._build)is not str
            or type(recipe._baseline_packet)is not int):_fail('packet_owner_source_types')
        if (type(packet)is not int or packet<=recipe._baseline_packet or io.phase=='discovery'):
            _fail('packet_owner_fresh_packet_required')
        # Raw and context are exact strings, not aliases. The original full
        # check below alone establishes the raw path -> canonical recipe path.
        if (raw[:2]!=identity[:2] or fields[3:5]!=raw[:2] or fields[5]!=raw[2]
            or fields[0]!=recipe._build or session.build_id!=recipe._build
            or type(session.module_base)is not int or session.module_base!=recipe._base):
            _fail('packet_owner_initial_identity_binding')
        recipe._require_owner(session,context)
        if (io.session is not session or recipe._session is not source[0] or recipe._context is not source[1]
            or recipe._fence is not source[2] or recipe._identity is not source[3]
            or type(recipe._baseline_packet)is not int or recipe._baseline_packet!=source[4]
            or type(recipe._base)is not int or recipe._base!=source[5]
            or type(recipe._build)is not str or recipe._build!=source[6]
            or _raw_packet_identity(session.game)!=raw or _packet_context_fields(context)!=fields
            or type(session.packet_id)is not int or session.packet_id!=packet):
            _fail('packet_owner_changed_during_full_entry_check')
        self._snapshot=(self,recipe,io,io.session,context,recipe._fence,identity,raw,fields,
            packet,recipe._baseline_packet,recipe._base,recipe._build)
        self._sealed_snapshot=self._snapshot
        self.require(recipe,io,context)
    def require(self,recipe,io,context,*,ended=False):
        if type(self)is not _PacketOwnerGuard or type(ended)is not bool:_fail('packet_owner_guard_type')
        s=self._snapshot
        if (s is not self._sealed_snapshot or type(s)is not tuple or len(s)!=13 or s[0] is not self or recipe is not s[1] or io is not s[2]
            or io.session is not s[3] or context is not s[4] or type(recipe)is not _ChildrenRecipe
            or type(io)is not ModuleWatchReads or recipe._session is not s[3] or recipe._context is not context
            or recipe._fence is not s[5] or recipe._identity is not s[6]
            or recipe._retired is not False or recipe._fence.retired is not False
            or type(recipe._baseline_packet)is not int or recipe._baseline_packet!=s[10]
            or type(recipe._base)is not int or recipe._base!=s[11]
            or type(recipe._build)is not str or recipe._build!=s[12]
            or type(io.session.module_base)is not int or io.session.module_base!=s[11]
            or type(io.session.build_id)is not str or io.session.build_id!=s[12]
            or io.session.closed or io.session.connection_failed):_fail('packet_owner_source_or_lifetime_changed')
        if _raw_packet_identity(io.session.game)!=s[7] or _packet_context_fields(context)!=s[8]:
            _fail('packet_owner_raw_identity_or_context_changed')
        packet=io.session.packet_id
        if ended:
            if packet is not None:_fail('packet_owner_end_not_consumed')
        elif type(packet)is not int or packet!=s[9]:_fail('packet_owner_packet_changed')


def _read_current_children_packet_owner(recipe,io,*,context,max_reads=3000,max_seconds=3,_clock=time.monotonic):
    guard=_PacketOwnerGuard(_PACKET_OWNER_ISSUER,recipe,io,context)
    pending=_read_current_children(recipe,io,context=context,max_reads=max_reads,max_seconds=max_seconds,
        _clock=_clock,_packet_owner_guard=guard)
    return pending
