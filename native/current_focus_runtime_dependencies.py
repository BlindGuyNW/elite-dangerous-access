"""Source-bound runtime dependency composition, research only.

String storage is the existing kind9/40-byte/UTF8 catalog contract. No enum
meaning, function invocation, property dispatch, projection or product proof.
"""
from dataclasses import dataclass,field
from types import SimpleNamespace
from collections import Counter
import hashlib,json,struct
from native.as3_catalog import BUILD_ID,decode_slot_rows,qualified_class_name
from native.current_focus_children_recipe import _IntegratedFocusChildrenRecipe
from native.current_focus_recipe import _rewrite_owned_keys
from native.ui_scheduler_registry import REGISTRY_RVA,_lock
from native.focus_manager_domain import DomainReader
from native.current_text_fence import current_text_exact_ranges

_ISSUER=object()
LOCK_RVA=REGISTRY_RVA+0x60
LATE_LOCKS_REQUEST=(LOCK_RVA+3,5)
MAX_STRING=256

class RuntimeDependenciesUnsupported(ValueError):pass
def fail(reason):raise RuntimeDependenciesUnsupported('current_runtime_dependencies_'+reason)
def q(raw):return int.from_bytes(raw,'little')
def overlap(a,b):return a[0]<b[1] and b[0]<a[1]
def pointer(p,aligned=True):
    if type(p)is not int or not 0<p<1<<47 or aligned and p&7:fail('pointer_invalid')
    return p

def _owned(io,key):
    raw=io.saved.get(key)
    if type(raw)is not bytes or len(raw)!=key[1]:fail('exact_source_key_missing')
    return raw

def _cover(io,address,size):
    found=[(key,raw[address-key[0]:address-key[0]+size]) for key,raw in io.saved.items()
        if key[0]<=address and address+size<=key[0]+key[1]]
    if not found or len({raw for _,raw in found})!=1:fail('source_coverage_missing_or_disagrees')
    return found[0][1]

def _text(io,node,slot):
    pointer(node);headerkey=(node,40,slot,node,40);header=_owned(io,headerkey)
    chars=pointer(q(header[:8]),False);size=struct.unpack_from('<I',header,32)[0]
    if not 1<=size<=MAX_STRING:fail('source_string_length_unsupported')
    charkey=(chars,size,node,chars,size);raw=_owned(io,charkey)
    try:text=raw.decode('utf8','strict')
    except UnicodeDecodeError:fail('source_string_utf8')
    if '\0'in text:fail('source_string_nul')
    return headerkey,charkey,header,raw,text

def _source_aliases(io,delegated):
    regions=sorted({(key[0],key[0]+key[1]) for key in delegated})
    if any(overlap(a,b) for i,a in enumerate(regions) for b in regions[i+1:]):fail('source_roles_overlap')
    for key in io.saved:
        if key not in delegated and any(overlap(r,region)
            for r in ((key[0],key[0]+key[1]),(key[2],key[2]+8)) for region in regions):
            fail('unclassified_source_data_or_owner_alias:'+repr(key))
    return regions

def _protection_delegation(original,field_keys,nk,ck):
    """Match original role records; remove exactly three authorized records.

    Never trim an arbitrary physical interval. Every other data/owner/vptr,
    focus/text/child role must be disjoint before any protection is removed.
    """
    delegated=tuple(field_keys)+(nk,ck)
    if (not field_keys or nk[1]!=40 or nk[4]!=40 or ck[2]!=nk[0]
        or nk[2]!=field_keys[0][0]):fail('protection_roles_unsupported')
    regions=tuple((k[0],k[0]+k[1]) for k in delegated)
    removable={(nk,'data'),(ck,'data'),(ck,'owner')}
    records=[];removed=[];children={key for p in original._children for key in p.keys}
    lock_interval=(original._io.session.module_base+LOCK_RVA,original._io.session.module_base+LOCK_RVA+8)
    def guard(interval,include_lock=True):
        if any(overlap(interval,r) for r in regions) or include_lock and overlap(interval,lock_interval):fail('protected_role_alias')
    for p in original._children:
        if set(p.keys)&set(delegated):fail('children_role_key_overlap')
        for role in p.recipe._roles:
            key=role.old_request
            guard((key[0],key[0]+key[1]));guard((key[2],key[2]+8))
            if role.role in ('skin_fixed','member_fixed'):records.append((key[0],key[0]+key[1]))
    for key in original._io.saved.keys()-children:
        for kind,interval in (('data',(key[0],key[0]+key[1])),('owner',(key[2],key[2]+8))):
            records.append(interval)
            if (key,kind) in removable:removed.append(interval)
            elif key==nk and kind=='owner' and interval==(field_keys[0][0],field_keys[0][0]+8):pass
            elif key not in field_keys:guard(interval)
            elif kind=='owner':guard(interval)
    for ob in original._objects:
        for interval in ((ob.address,ob.address+8),)+tuple((ob.address+o,ob.address+o+n) for o,n in ob.fields):
            guard(interval);records.append(interval)
    for rva,raw in original._io.modules.items():
        interval=(original._io.session.module_base+rva[0],original._io.session.module_base+rva[0]+rva[1])
        guard(interval,False);records.append(interval)
    for role in original._base_recipe._roles:
        interval=(role.address,role.address+role.size)
        guard(interval);guard((role.owner_slot,role.owner_slot+8));records.append(interval)
    text_exact=original._base_recipe._text_refresh.baseline_other_exact_ranges
    # The final cold IO may add an object type diagnostic after the text
    # recipe was created. Every retained text range must still have an exact
    # module/object role; final additional type ranges were checked above.
    if Counter(text_exact)-Counter(current_text_exact_ranges(original._io)):fail('text_exact_source_roles_changed')
    # These are precisely the already-checked module/object roles. The module
    # lock bytes keep their footprint protection despite their current value.
    for interval in text_exact:guard(interval,False)
    if Counter(records)!=Counter(original._protected):fail('original_protection_records_changed')
    expected=Counter(((nk[0],nk[0]+40),(ck[0],ck[0]+ck[1]),(ck[2],ck[2]+8)))
    if Counter(removed)!=expected:fail('protection_delegation_coverage_missing')
    return expected

@dataclass(frozen=True)
class _RuntimeDependencies:
    _issuer:object
    _original:object
    _context:object
    _field:tuple
    _node:tuple
    _chars:tuple
    _old_node_raw:bytes
    _old_chars_raw:bytes
    _source_keys:tuple
    _proof_json:str
    _partition_guard:object=field(default=None,init=False,repr=False,compare=False)
    def __post_init__(self):
        if self._issuer is _ISSUER:
            from native.current_runtime_partition_guard import seal_runtime_partition
            object.__setattr__(self,'_partition_guard',seal_runtime_partition(self))
    def _require_owner(self,session,context):
        if self._issuer is not _ISSUER or context is not self._context:fail('issuer_or_context')
        self._original._require_owner(session,context)
        self._partition_guard.require(self)
    @property
    def _io(self):return self._original._io
    @property
    def _retired(self):return self._original._retired
    @property
    def _field_keys(self):
        return tuple(k for k,_ in self._source_keys if k[:2]==self._field[:2] and k[3:]==self._field[3:])
    def retire(self):
        self._original.retire()
        self._original._fence.retire()
    def to_record(self):
        r=self._original.to_record()
        r.update(kind='private_current_focus_runtime_dependencies_research',
            original_integrated_capability_preserved=True,runtime_dependency_source=json.loads(self._proof_json),
            projection_binding_verified=False,selected_roster_input_route_equivalence_verified=False)
        return r

def compile_runtime_dependencies(integrated,report,context):
    if type(integrated)is not _IntegratedFocusChildrenRecipe:fail('exact_integrated_required')
    integrated._require_owner(integrated._io.session,context)
    io=integrated._io;s=io.session
    if (type(report)is not dict or report.get('complete')is not True or report.get('build_id')!=BUILD_ID
        or report.get('request_count')!=integrated._source_count
        or report.get('packet_end',{}).get('packet_id')!=integrated._fence.baseline_packet_id
        or report.get('game')!=s.game or int(report.get('module_base','0'),0)!=s.module_base):fail('same_cold_report_required')
    try:
        details=report['candidates'][0]['details']
        callbacks=details['input_route']['callback_registry']['methods']['OnInputButton']['callbacks']
        if len(callbacks)!=1:fail('callback_ambiguous')
        callback=callbacks[0];t=callback['target'];receiver=pointer(int(t['receiver'],0))
        tag=int(t['tagged_payload'],0);slot=pointer(int(t['payload_owner_slot'],0));traits=pointer(int(t['traits'],0))
        if (tag!=receiver|2 or int(callback['payload_raw'],0)!=tag
            or int(callback['value_address'],0)+0x20!=slot or q(_cover(io,slot,8))!=tag):fail('tagged_callback_source_disagrees')
        if _owned(io,(receiver+0x28,8,slot,tag,4094))!=struct.pack('<Q',traits):fail('receiver_traits_disagrees')
        actual_class=qualified_class_name(lambda *key:_owned(io,key),build_id=BUILD_ID,
            module_base=s.module_base,traits=traits,traits_owner_slot=receiver+0x28)
        if actual_class!=t['class'] or actual_class['qualified_name']!='core.input::InputManager':fail('receiver_class_disagrees')
        vt=int(t['object_vtable_rva'],0)
        obj=(receiver,vt,((0,8),(0x28,8)))
        expected={(0,8):struct.pack('<Q',s.module_base+0x04e0a3d0),(0x28,8):struct.pack('<Q',traits)}
        if vt!=0x04e0a3d0 or io.objects.get(obj)!=expected:fail('receiver_native_type_disagrees')
        catalogs=t['catalog'];matches=[]
        if int(catalogs['instance'],0)!=receiver or int(catalogs['traits'],0)!=traits:fail('catalog_owner_disagrees')
        for c in catalogs['containers']:
            array=int(c['slot_array'],0);count=c['own_count'];container=int(c['address'],0)
            for row in c['slots']:
                if row.get('name')=='_mostRecentInputMethod':
                    address=int(row['row_address'],0);raw=bytes.fromhex(row['raw_hex'])
                    key=(array,count*64,container+16,array,count*64)
                    source=_owned(io,key)
                    if not array<=address<address+64<=array+len(source) or address-array!=row['relative_index']*64:fail('row_location_disagrees')
                    if source[address-array:address-array+64]!=raw:fail('row_source_disagrees')
                    decoded,=decode_slot_rows(raw,c['base_index']+row['relative_index'])
                    if any(row.get(k)!=decoded[k] for k in ('index','next_index','flags','storage_kind','storage','offset_or_index')):fail('reported_field_row_disagrees')
                    if (decoded['storage_kind']!=9 or decoded['offset_or_index']!=0x88
                        or decoded['name_node']!=int(row['name_node'],0)
                        or decoded['namespace_pointer']!=int(row['namespace_pointer'],0)):fail('field_kind_or_metadata_disagrees')
                    _,_,_,_,name=_text(io,decoded['name_node'],address)
                    if name!='_mostRecentInputMethod':fail('field_name_disagrees')
                    ns=details['input_route_gate']['current_qnames']['_enabled']['namespace']
                    if (int(ns['address'],0)!=decoded['namespace_pointer'] or ns['kind_low4']!=3 or ns['uri']['text']!=''):fail('field_namespace_disagrees')
                    view=DomainReader(lambda *key:_owned(io,key),s.module_base,128,3)
                    if view.namespace(int(ns['address'],0),int(ns['owner_slot'],0),'')!=ns:fail('namespace_source_disagrees')
                    declaring_file=q(raw[40:48]);method=t['method']
                    if declaring_file!=int(method['abc_file'],0):fail('declaring_file_disagrees')
                    view.typed(declaring_file,int(method['abc_file_owner_slot'],0),0x148,'file')
                    # Namespace identity comes from the same source's verified
                    # _enabled QName, not a newly claimed property dispatch.
                    field=(receiver+0x88,8,slot,tag,4094)
                    node=pointer(q(_owned(io,field)))
                    nk,ck,nh,chars,text=_text(io,node,field[0])
                    if row.get('value',{}).get('raw_hex')!=struct.pack('<Q',node).hex() or row['value'].get('value')!=text:fail('field_value_disagrees')
                    matches.append((row,key,field,nk,ck,nh,chars,text))
        if len(matches)!=1:fail('field_binding_ambiguous')
        row,rowkey,field,nk,ck,nh,chars,text=matches[0]
        # The same original registry exposes this exact receiver through two
        # callbacks. Both real GFx payload owners stay enrolled, never erased.
        fields=[];callback_proofs=[]
        methods=details['input_route']['callback_registry']['methods']
        for external,internal in (('OnInputButton','onInputButton'),('ReceivingButtons','onReceivingButtons')):
            members=methods[external]['callbacks']
            if len(members)!=1:fail('alias_callback_ambiguous')
            cb=members[0];target=cb['target'];method=target['method']
            alias_slot=pointer(int(target['payload_owner_slot'],0))
            if (int(target['receiver'],0)!=receiver or int(target['traits'],0)!=traits
                or target['class']!=actual_class or int(target['tagged_payload'],0)!=tag
                or int(cb['value_address'],0)+0x20!=alias_slot or int(cb['payload_raw'],0)!=tag
                or q(_cover(io,alias_slot,8))!=tag or q(_cover(io,alias_slot+8,8))!=method['index']
                or int(cb['aux_raw'],0)!=method['index'] or method['name']!=internal
                or _cover(io,int(method['value_address'],0),32)!=bytes.fromhex(method['value_hex'])):
                fail('alias_callback_target_disagrees')
            matching=[r for c in target['catalog']['containers'] for r in c['slots'] if r.get('name')=='_mostRecentInputMethod']
            if len(matching)!=1 or matching[0]['raw_hex']!=row['raw_hex'] or matching[0]['row_address']!=row['row_address']:
                fail('alias_field_metadata_disagrees')
            bindings=method['bindings']
            if len(bindings)!=1:fail('callback_method_binding_ambiguous')
            binding=bindings[0];raw=bytes.fromhex(binding['raw_hex']);address=int(binding['row_address'],0)
            decoded,=decode_slot_rows(raw,0)
            if (decoded['storage_kind']!=11 or decoded['offset_or_index']!=method['index']
                or _cover(io,address,64)!=raw or _text(io,decoded['name_node'],address)[4]!=internal):
                fail('callback_method_source_disagrees')
            alias=(field[0],8,alias_slot,tag,4094)
            if _owned(io,alias)!=_owned(io,field):fail('alias_pointer_value_disagrees')
            fields.append(alias);callback_proofs.append({'registered_method':external,'receiver_method':internal,
                'payload_owner_slot':hex(alias_slot),'field_key':alias,'method_index':method['index'],
                'binding_row_sha256':hashlib.sha256(raw).hexdigest()})
        if len(set(fields))!=2:fail('callback_owner_alias_duplicate')
    except (KeyError,TypeError,ValueError,OverflowError) as error:
        if isinstance(error,RuntimeDependenciesUnsupported):raise
        fail('cold_metadata_incomplete:'+type(error).__name__)
    lock=io.modules.get((LOCK_RVA,8))
    if type(lock)is not bytes or len(lock)!=8:fail('lock_source_missing')
    _locks(lock)
    delegated=tuple(fields)+(nk,ck)
    regions=_source_aliases(io,delegated)
    for ob in integrated._objects:
        if any(overlap(interval,r) for interval in ((ob.address,ob.address+8),)+tuple((ob.address+off,ob.address+off+n) for off,n in ob.fields) for r in regions):fail('object_alias')
    if not set(delegated).isdisjoint(integrated._base_recipe._text_refresh.dynamic_keys):fail('text_alias')
    proof={'receiver':hex(receiver),'traits':hex(traits),'tagged_owner':hex(tag),'payload_owner_slot':hex(slot),
        'class':'core.input::InputManager','field_row':row,'row_source_key':rowkey,
        'row_sha256':hashlib.sha256(bytes.fromhex(row['raw_hex'])).hexdigest(),
        'catalog_storage_kind':9,'field_offset':0x88,'namespace_kind':3,'namespace_uri':'',
        'callback_aliases':callback_proofs,
        'original_property_dispatch_verified':False,'cold_utf8_value':text,
        'lock_rva':LOCK_RVA,'lock_policy':'fast high4 zero/low28 reader count allowed; slow must zero',
        'input_method_product_meaning_verified':False}
    cap=_RuntimeDependencies(_ISSUER,integrated,context,field,nk,ck,nh,chars,
        tuple((key,_owned(io,key)) for key in delegated),json.dumps(proof,sort_keys=True))
    cap._require_owner(s,context)
    return cap

def _locks(raw):
    if type(raw)is not bytes or len(raw)!=8:fail('lock_shape')
    fast,slow=struct.unpack('<2I',raw)
    try:
        _lock(fast,'registry_fast',readers_allowed=True);_lock(slow,'registry_slow',readers_allowed=False)
    except ValueError:fail('lock_busy_or_unsupported')
    return fast,slow

def _transform(cap,program):
    """Split exact delegated tuples; every other original byte stays fixed."""
    if type(cap)is not _RuntimeDependencies or cap._issuer is not _ISSUER:fail('private_capability_required')
    delegated={key:raw for key,raw in cap._source_keys};seen={key:set() for key in delegated};lock_seen=set();out=[]
    for kind,args,expected,size,role in program:
        if kind=='module':
            rva,n=args;labels=['runtime_locks' if LOCK_RVA<=rva+i<LOCK_RVA+8 else role for i in range(n)]
            for i,label in enumerate(labels):
                if label=='runtime_locks':lock_seen.add(rva+i)
        elif kind=='read':
            a,n,*owners=args;labels=[role]*n
            for key,raw in delegated.items():
                if tuple(owners)!=key[2:]:continue
                for i in range(n):
                    if key[0]<=a+i<key[0]+key[1]:
                        if role!='fixed' or expected[i]!=raw[a+i-key[0]]:fail('program_role_or_source_conflict')
                        labels[i]='runtime_input_pointer' if key in cap._field_keys else 'runtime_delegated_string'
                        seen[key].add(a+i)
        else:out.append((kind,args,expected,size,role));continue
        off=0
        while off<len(labels):
            start=off;label=labels[off];off+=1
            while off<len(labels) and labels[off]==label:off+=1
            if label=='runtime_delegated_string':continue
            request=(args[0]+start,off-start,*args[2:])
            out.append((kind,request,expected[start:off],off-start,label))
    if lock_seen!=set(range(LOCK_RVA,LOCK_RVA+8)) or any(seen[key]!=set(range(key[0],key[0]+key[1])) for key in delegated):fail('program_exact_coverage_missing')
    return out

def _subtract(protected,cap):
    removals=cap._partition_guard.removals(cap)
    result=[]
    for interval in protected:
        if removals[interval]:removals[interval]-=1
        else:result.append(interval)
    if any(removals.values()):fail('protected_record_missing')
    return tuple(result)

def _old_anchor_guard(cap,io,current_node,current_chars=None):
    forbidden=[]
    if current_node!=cap._node[0]:forbidden.append((cap._field[0],cap._node[0]))
    if current_node!=cap._node[0] or current_chars is not None and current_chars!=cap._chars[0]:
        forbidden.append((cap._node[0],cap._chars[0]))
    if any(k[2:4] in forbidden for k in io.saved):fail('old_string_anchor_reintroduced')

def _guard_request(cap,key,samples,pending,phase):
    if pending is not None:
        regions=((pending['node_key'][0],pending['node_key'][0]+40),
            (pending['chars_key'][0],pending['chars_key'][0]+pending['chars_key'][1]))
        if any(overlap((key[0],key[0]+key[1]),r) for r in regions):
            if phase!='late_runtime_dependencies' or key not in (pending['node_key'],pending['chars_key']):fail('runtime_string_alias_with_other_read')
    raw=samples.get('runtime_input_pointer')
    if raw is None:return
    node=q(raw)
    if node!=cap._node[0] and key[2:4] in ((cap._field[0],cap._node[0]),(cap._node[0],cap._chars[0])):fail('old_string_anchor_reintroduced')
    if pending is not None and pending['chars_key'][0]!=cap._chars[0] and key[2:4]==(cap._node[0],cap._chars[0]):fail('old_chars_anchor_reintroduced')

def _read_current(cap,io,samples,protected,arrays):
    raw=samples.get('runtime_input_pointer');locks=samples.get('runtime_locks')
    if type(raw)is not bytes or len(raw)!=8:fail('input_pointer_sample_missing')
    _locks(locks);node=pointer(q(raw));_old_anchor_guard(cap,io,node)
    if io.session.module_base<=node<io.session.module_base+io.session.module_size:fail('node_in_main_image')
    nk=(node,40,cap._field[0],node,40)
    if any(overlap((node,node+40),r) for r in tuple(protected)+tuple(arrays.values())):fail('node_alias')
    header=io.read(*nk);chars=pointer(q(header[:8]),False);n=struct.unpack_from('<I',header,32)[0]
    if not 1<=n<=MAX_STRING:fail('current_string_length_unsupported')
    if io.session.module_base<=chars<io.session.module_base+io.session.module_size:fail('chars_in_main_image')
    if chars+n>=1<<47 or any(overlap((chars,chars+n),r) for r in tuple(protected)+tuple(arrays.values())+((node,node+40),)):fail('chars_alias')
    ck=(chars,n,node,chars,n);text_raw=io.read(*ck)
    try:text=text_raw.decode('utf8','strict')
    except UnicodeDecodeError:fail('current_string_utf8')
    if '\0'in text:fail('current_string_nul')
    _old_anchor_guard(cap,io,node,chars)
    return {'node_key':nk,'chars_key':ck,'header':header,'chars':text_raw,'pointer':raw,'locks':locks,'text':text}

def _late(cap,io,pending):
    # Reverse dependency order; lock was encountered first in forward program.
    for key,expected in ((pending['chars_key'],pending['chars']),(pending['node_key'],pending['header']))+tuple((key,pending['pointer']) for key in reversed(cap._field_keys)):
        if io.read(*key)!=expected:fail('late_string_changed')
    # The first three bytes are only fast-lock reader counts. A change
    # between native samples must not reject an otherwise stable lock.
    locks=io.module_read(*LATE_LOCKS_REQUEST)
    if locks!=pending['locks'][-LATE_LOCKS_REQUEST[1]:]:fail('late_locks_changed')
    _old_anchor_guard(cap,io,pending['node_key'][0],pending['chars_key'][0])

def _current_record(pending):
    fast,slow=_locks(pending['locks'])
    return {'input_method_utf8':pending['text'],'input_method_semantic_mapping_verified':False,
        'string_node':hex(pending['node_key'][0]),'string_header_hex':pending['header'].hex(),
        'chars_address':hex(pending['chars_key'][0]),'length_bytes':len(pending['chars']),
        'utf8_bytes_hex':pending['chars'].hex(),'registry_fast_lock_raw':fast,'registry_slow_lock_raw':slow,
        'original_property_dispatch_verified':False,'product_eligible':False,'projection_binding_verified':False}

def refresh_runtime_dependencies(recipe,session,context,**kwargs):
    from native.current_focus_children_refresh import refresh_focus_children
    if type(recipe)is not _RuntimeDependencies:fail('private_composition_required')
    return refresh_focus_children(recipe._original,session,context,_runtime_dependencies=recipe,**kwargs)
