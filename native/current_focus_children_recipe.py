"""Offline research compiler: exact owned children keys, never range deletion.

No refresh executor, external end gate, lease, source enrollment or product API.
The original compiler/helper modules in this overlay are frozen byte copies.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import struct
from types import SimpleNamespace

from native.as3_catalog import BUILD_ID, qualified_class_name
from native.current_menu_probe import VT
from native.current_read_fence import CurrentReadFence
from native.help_menu_probe import TEXT_INSTANCE_VTABLE, TEXT_BRIDGE_VTABLE
from native.current_focus_recipe import (
    _compile_current_cold, _ColdBytes, _ColdByteRanges, _catalogs, _binding, _number, _rewrite_owned_keys, _Segment,
    FocusRecipeUnsupported)
from native.current_children_recipe import (
    _compile_owned_children, _NamedSkin, _RequiredWrapper, _node_requests, _array_header, _members, _program, ChildrenUnsupported)

_ISSUER=object()


class FocusChildrenUnsupported(ValueError):
    def __init__(self,reason,unclassified=()):
        self.reason,self.unclassified=reason,tuple(deepcopy(tuple(unclassified)))
        super().__init__('current_focus_children_'+reason)
    def to_record(self):
        return {'complete':False,'classification_complete':False,'reason':self.reason,
                'unclassified':deepcopy(list(self.unclassified)),'product_eligible':False,
                'normal_focus_transition_supported':False,'current_observation_issued':False}


def _fail(reason,entries=()): raise FocusChildrenUnsupported(reason,entries)


def _owned(io,key):
    raw=io.saved.get(key)
    if type(raw) is not bytes or len(raw)!=key[1]:_fail('same_cold_exact_owned_read_missing',[list(key)])
    return raw


def _class(io,traits):
    owners=[k[2] for k in io.saved if k[:2]==(traits,8) and k[3:]==(traits,0xe8)]
    if not owners:_fail('class_original_owner_missing')
    # Use an actually sampled Traits owner, never invent an owner for another
    # instance sharing the same current Traits pointer.
    value=qualified_class_name(lambda *key:_owned(io,key),build_id=BUILD_ID,
        module_base=io.session.module_base,traits=traits,traits_owner_slot=owners[0])
    return value


def _instance(io,description,slot,*,text=False):
    s,t,d=(_number(description[k]) for k in ('as3','traits','display'))
    if _number(description['owner_slot'])!=slot:_fail('named_instance_owner_disagrees')
    vptr,actual_traits,actual_display=(struct.unpack('<Q',_owned(io,(s+offset,8,slot,s,0x90)))[0]
                                     for offset in (0,0x28,0x88))
    types=(TEXT_INSTANCE_VTABLE,) if text else (0x04e15b00,0x04e15998)
    if vptr-io.session.module_base not in types or actual_traits!=t or actual_display!=d:
        _fail('named_instance_bytes_disagree')
    flags=_owned(io,(d+0x6a,4,s+0x88,d,0xe8));index=flags[3]
    bridge=_owned(io,(d+index*4,32,s+0x88,d,0x500)) if index else b''
    wanted=TEXT_BRIDGE_VTABLE if text else VT['movieclip_bridge']
    if (not index or struct.unpack_from('<Q',bridge)[0]!=io.session.module_base+wanted or
            (struct.unpack_from('<Q',bridge,16)[0] or struct.unpack_from('<Q',bridge,8)[0])!=s or
            struct.unpack_from('<Q',bridge,24)[0]!=d):_fail('named_instance_bridge_disagrees')
    return s,t,d


def _field(io,cold,catalogs,owner,traits,owner_slot,name,description,proof):
    row_address,row=_binding(cold,catalogs,traits,name,3)
    offset=row['offset_or_index'];slot=owner+offset
    pointer=struct.unpack('<Q',_owned(io,(slot,8,owner_slot,owner,offset+8)))[0]
    if (proof.get('type')!='reference_wrapper' or _number(proof['row_address'])!=row_address or
            _number(proof['offset'])!=offset or _number(proof['value'])!=pointer or
            _number(description['as3'])!=pointer):_fail('original_named_binding_disagrees:'+name)
    identity={'name':name,'row_address':hex(row_address),'name_node':row['name_node'],
        'namespace_pointer':row['namespace_pointer'],'row_sha256':hashlib.sha256(bytes.fromhex(row['raw_hex'])).hexdigest(),
        'declaring_file':hex(struct.unpack_from('<Q',bytes.fromhex(row['raw_hex']),40)[0])}
    return slot,identity


def _path(io,display,slot,ancestor):
    path=[];seen=set();current=display;owner_slot=slot
    while True:
        if current in seen or len(path)>=32:_fail('named_parent_cycle_or_depth')
        seen.add(current);path.append(current)
        raw_vptr=_owned(io,(current,8,owner_slot,current,0xe8))
        flags=_owned(io,(current+0x6a,4,owner_slot,current,0xe8))
        if int.from_bytes(raw_vptr,'little')-io.session.module_base not in (VT['container'],VT['text']) or not int.from_bytes(flags[:2],'little')&0x4000:
            _fail('named_path_type_or_visibility')
        parent=int.from_bytes(_owned(io,(current+0x38,8,owner_slot,current,0xe8)),'little')
        if current==ancestor:return tuple(path)
        header=(parent+0xd8,16,current+0x38,parent,0xe8)
        array,count=_array_header(_owned(io,header))
        array_key=(array,count*16,parent+0xd8,array,count*16)
        members=_members(array,count,_owned(io,array_key) if count else b'')
        if current not in members:_fail('named_path_current_membership_missing')
        # This is the exact original second owner path, not just a raw parent.
        for key in _node_requests(current,members[current]):_owned(io,key)
        owner_slot=current+0x38;current=parent


def _text_field(io,fence,control,field,text_s,text_d):
    view_slot=text_d+0xe0
    view=int.from_bytes(_owned(io,(view_slot,8,text_s+0x88,text_d,0xe8)),'little')
    document=int.from_bytes(_owned(io,(view+0x10,8,view_slot,view,0x18)),'little')
    document_key=(document+0x18,16,view+0x10,document,0x28)
    matches=[value for value in fence.text_refresh.fields if value.document_key==document_key]
    if len(matches)!=1 or matches[0].text!=control[field]:_fail('named_text_recipe_disagrees')
    return document_key


@dataclass(frozen=True)
class _ChildrenPartition:
    index: int
    recipe: object
    keys: tuple
    provenance: tuple


def _derive_partition(io,result,fence,context,base,index,control,cold,catalogs,source_guard):
    row=base._roster[index];row_s,row_t,row_d,row_slot=(row[k] for k in ('as3','traits','display','slot'))
    label_source=control['label_source'];named=label_source['named_path']
    if len(named)!=2 or named[0].get('via')!='_skin':_fail('named_skin_path_invalid')
    skin_description=named[0]['instance']
    skin_slot,skin_binding=_field(io,cold,catalogs,row_s,row_t,row_slot,'_skin',skin_description,named[0]['binding'])
    skin_s,skin_t,skin_d=_instance(io,skin_description,skin_slot)
    actual_class=_class(io,skin_t)
    if actual_class['qualified_name']!='skins::HMenuGlowButtonSkin' or skin_description['class']!=actual_class:
        _fail('original_skin_class_disagrees')
    skin=_NamedSkin(skin_d,skin_s+0x88);wrappers=[];provenance=[]
    root=_number(result['candidates'][0]['chain']['root'])
    skin_path=_path(io,skin_d,skin_s+0x88,row_d)
    for field,name in (('label','labelField'),('description','descriptionField')):
        declared=[r for cat in catalogs if _number(cat['containers'][0]['address'])==skin_t+0x28
                  for group in cat['containers'] for r in group['slots'] if r.get('name')==name]
        if field=='description' and control.get('description_state')=='absent':
            if declared:_fail('declared_description_not_absent')
            continue
        source=control[field+'_source'];path=source['named_path']
        if len(path)!=2 or path[0]!=named[0] or path[1].get('via')!=name or path[1].get('native_text_instance_verified') is not True:
            _fail('named_text_path_invalid')
        text_description=path[1]['instance']
        slot,binding=_field(io,cold,catalogs,skin_s,skin_t,skin_slot,name,text_description,path[1]['binding'])
        text_s,_text_t,text_d=_instance(io,text_description,slot,text=True)
        if any(_number(source['text_field'][k])!=_number(text_description[k]) for k in ('as3','traits','display','owner_slot')):
            _fail('named_text_identity_disagrees')
        to_row=_path(io,text_d,text_s+0x88,row_d)
        to_root=_path(io,text_d,text_s+0x88,root)
        if skin_d not in to_row or to_row.index(skin_d)<2:_fail('named_text_container_wrapper_missing')
        wrapper=to_row[to_row.index(skin_d)-1]
        if (tuple(map(_number,control[field+'_to_renderer']))!=to_row or
                tuple(map(_number,control[field+'_to_root']))!=to_root or
                tuple(map(_number,source['display_path_to_root']))!=to_root):_fail('named_path_bytes_disagree')
        document_key=_text_field(io,fence,control,field,text_s,text_d)
        wrappers.append(_RequiredWrapper(field,wrapper))
        provenance.append({'role':field,'binding':binding,'text_as3':hex(text_s),'text_display':hex(text_d),
                           'document_key':list(document_key),'path_to_root':list(map(hex,to_root))})
    keys=list(_node_requests(skin_d,skin.owner_slot))
    headers=[k for k in io.saved if k[:2]==(skin_d+0xd8,16) and k[3:]==(skin_d,0xe8)]
    if not headers:_fail('skin_header_missing')
    array,count=_array_header(_owned(io,headers[0]));array_key=(array,count*16,skin_d+0xd8,array,count*16)
    members=_members(array,count,_owned(io,array_key) if count else b'')
    keys+=headers
    if count:keys.append(array_key)
    for wrapper in wrappers:
        if wrapper.display not in members:_fail('wrapper_not_current_member')
        keys+=list(_node_requests(wrapper.display,members[wrapper.display]))
    recipe=_compile_owned_children(io,result=result,fence=fence,context=context,skin=skin,
        wrappers=tuple(wrappers),known_keys=tuple(keys),_shared_source=source_guard)
    provenance.insert(0,{'skin_as3':hex(skin_s),'skin_traits':hex(skin_t),'skin_display':hex(skin_d),
        'skin_binding':skin_binding,'original_class':actual_class,'skin_path_to_row':list(map(hex,skin_path))})
    return _ChildrenPartition(index,recipe,tuple(keys),tuple(provenance))


def _overlap(first,second):return first[0]<second[1] and second[0]<first[1]


def _check_protected(io,base,partitions):
    delegated={key for p in partitions for key in p.keys}
    if sum(len(p.keys) for p in partitions)!=len(delegated):_fail('children_partitions_share_owned_key')
    variable=[]
    for p in partitions:
        seen=set()
        for role in p.recipe._roles:
            if role.role not in ('children_header','children_array'):continue
            key=role.old_request;interval=(key[0],key[0]+key[1])
            if (interval,role.role) in seen:continue
            seen.add((interval,role.role));variable.append((interval,p.index,role.role))
    protected=[]
    for p in partitions:
        for role in p.recipe._roles:
            if role.role in ('skin_fixed','member_fixed'):
                key=role.old_request
                protected.append(((key[0],key[0]+key[1]),'delegated_fixed_bytes',key))
    for key in io.saved.keys()-delegated:
        protected.extend([((key[0],key[0]+key[1]),'remaining_owned_bytes',key),
                          ((key[2],key[2]+8),'remaining_owner_slot',key)])
    # Both dynamic text raw and ordinary exact text data remain in this list.
    for address,vt,fields in io.objects:
        protected.append(((address,address+8),'object_vptr',None))
        protected.extend(((address+o,address+o+s),'object_field',None) for o,s in fields)
    protected.extend(((io.session.module_base+rva,io.session.module_base+rva+size),'module',None) for rva,size in io.modules)
    protected.extend(((r.address,r.address+r.size),'focus_role',None) for r in base._roles)
    errors=[]
    for interval,index,role in variable:
        for other,kind,key in protected:
            if _overlap(interval,other):errors.append({'partition':index,'role':role,'interval':interval,
                'protected_kind':kind,'protected_interval':other,'request':list(key) if key else None})
    for pos,(interval,index,role) in enumerate(variable):
        for other,other_index,other_role in variable[pos+1:]:
            if _overlap(interval,other):errors.append({'partition':index,'other_partition':other_index,
                'role':role,'other_role':other_role,'reason':'variable_ranges_overlap'})
    if errors:_fail('protected_dependency_overlap',errors)
    return delegated,tuple((a,b) for (a,b),_kind,_key in protected)


class _IntegratedFocusChildrenRecipe:
    def __init__(self,issuer,*,io,fence,context,base,partitions,segments,objects,modules,protected,counts,source_count,
                 _shared_source=None):
        if issuer is not _ISSUER:_fail('private_issuer_required')
        self._io,self._fence,self._context,self._base_recipe=io,fence,context,base
        self._children=tuple(partitions);self._segments=tuple(segments)
        self._objects,self._modules=tuple(objects),tuple(modules)
        self._protected=tuple(protected);self._counts=dict(counts);self._retired=False
        self._source_count=source_count
        from native.current_cold_source_guard import _ColdSourceGuard, seal_cold_source
        if _shared_source is None:
            _shared_source=seal_cold_source(io,fence)
        elif type(_shared_source) is not _ColdSourceGuard:
            _fail('exact_shared_cold_source_required')
        else:
            _shared_source.require(io,fence)
        self._source_guard=_shared_source
    def _require_owner(self,session,context):
        if self._retired or self._fence.retired or self._io.session is not session or context is not self._context:
            _fail('source_fence_context_or_retirement_changed')
        if self._io.count!=self._source_count:_fail('source_io_count_changed')
        try:
            self._base_recipe._require_owner(session,context)
            self._source_guard.require(self._io,self._fence)
            for p in self._children:p.recipe._require_owner(session,context)
        except (ChildrenUnsupported,FocusRecipeUnsupported) as error:
            _fail('source_capability_invalid:'+error.reason,getattr(error,'unclassified',()))
    def retire(self):
        self._retired=True;self._base_recipe.retire()
        for p in self._children:p.recipe.retire()
    def to_record(self):
        return {'kind':'private_current_focus_children_compiler_research','classification_complete':True,
            'product_eligible':False,'normal_focus_transition_supported':False,'current_observation_issued':False,
            'fresh_packet_executor_implemented':False,'selected_roster_input_route_equivalence_verified':False,
            'single_external_native_end_integrated':False,'fresh_children_alias_guard_implemented':False,
            'enabled':None,'activation_available':None,'byte_counts':dict(self._counts),
            'original_focus_recipe':self._base_recipe.to_record(),
            'children_partitions':[{'index':p.index,'recipe':p.recipe.to_record(),'provenance':deepcopy(list(p.provenance))} for p in self._children],
            'remaining_segments':[{'request':list(s.request),'role':s.role,'raw_sha256':hashlib.sha256(s.expected).hexdigest()} for s in self._segments],
            'all_original_text_recipe_retained':True,'unclassified':[],
            'cold_variable_overlap_guards_verified':True,
            'all_source_host_text_original_route_gates_still_required':True}


def _compile_impl(io,result,*,fence,context):
    source_count=getattr(io,'count',None)
    base=_compile_current_cold(io,result,fence=fence,context=context)
    from native.current_cold_source_guard import seal_cold_source
    source_guard=seal_cold_source(io,fence)
    controls=result['candidates'][0]['details']['artifacts']['renderer-summary.json']['controls']
    cold=_ColdBytes(io);catalogs=list(_catalogs(result['candidates'][0]['details']['artifacts']))
    partitions=tuple(_derive_partition(io,result,fence,context,base,i,control,cold,catalogs,source_guard)
                     for i,control in enumerate(controls))
    delegated,protected=_check_protected(io,base,partitions)
    old_focus=int(base._observation['as3'],16);old=next(row for row in base._roster if row['as3']==old_focus)
    saved,rewrites=_rewrite_owned_keys(io.saved,base._roles,old_focus=old_focus,
        focus_address=base._roles[0].address,stable_roster_slot=old['slot'])
    if rewrites!=list(base._rewrites):_fail('original_focus_owner_rewrite_changed')
    dynamic_keys=base._text_refresh.dynamic_keys
    if not delegated<=saved.keys() or not delegated.isdisjoint(dynamic_keys):
        _fail('owned_partition_or_text_role_conflict')
    remaining={key:raw for key,raw in saved.items() if key not in delegated}
    proxy=SimpleNamespace(saved=remaining,objects=io.objects,modules=io.modules,session=io.session)
    heap,objects,modules=CurrentReadFence._compile(proxy,excluded=dynamic_keys)
    role_at={address:r.name for r in base._roles for address in range(r.address,r.address+r.size)}
    segments=[];counts=Counter()
    for block in heap:
        offset=0
        while offset<len(block.expected):
            start=offset;role=role_at.get(block.address+offset,'fixed');offset+=1
            while offset<len(block.expected) and role_at.get(block.address+offset,'fixed')==role:offset+=1
            raw=block.expected[start:offset]
            segments.append(_Segment((block.address+start,len(raw),block.slot,block.owner,block.span),raw,role))
            counts[role]+=len(raw)
    # Reconstruct key-by-key coverage after merging; an address-only success
    # must never mask a lost owner group or unobserved gap.
    owned_ranges=defaultdict(list)
    for segment in segments:
        owned_ranges[segment.request[2:]].append((segment.request[0],segment.expected))
    coverage={owner:_ColdByteRanges(blocks) for owner,blocks in owned_ranges.items()}
    for key,raw in remaining.items():
        if key in dynamic_keys:continue
        ranges=coverage.get(key[2:])
        if ranges is None or ranges.read(key[0],key[1])!=raw:
            _fail('remaining_exact_owned_coverage_lost',[list(key)])
    if tuple(objects)!=base._objects or tuple(modules)!=base._modules:_fail('object_or_module_program_changed')
    counts.update(delegated_owned_keys=len(delegated),delegated_source_bytes=sum(len(saved[k]) for k in delegated),
        remaining_owned_keys=len(remaining),existing_text_recipe_fields=len(base._text_refresh.fields))
    result_recipe=_IntegratedFocusChildrenRecipe(_ISSUER,io=io,fence=fence,context=context,base=base,
        partitions=partitions,segments=segments,objects=objects,modules=modules,protected=protected,counts=counts,
        source_count=source_count,_shared_source=source_guard)
    result_recipe._require_owner(io.session,context)
    return result_recipe


def _compile_focus_children(io,result,*,fence,context):
    try:return _compile_impl(io,result,fence=fence,context=context)
    except FocusChildrenUnsupported:raise
    except (ChildrenUnsupported,FocusRecipeUnsupported) as error:
        _fail('source_rejected:'+error.reason,getattr(error,'unclassified',()))
    except (KeyError,IndexError,TypeError,ValueError,struct.error) as error:
        _fail('cold_semantic_shape_or_raw_rejected:'+type(error).__name__,[{'message':str(error)}])
