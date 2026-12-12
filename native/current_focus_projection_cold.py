"""Cold-only typed projection descriptors; no fresh result consumer or product API.

The real currently-selected cold row is checked against the existing projector.
Other rows are typed hypotheses tied to this exact owned cold program, never
rewritten reports or issued PreparedCurrentMenu/current-observation objects.
"""
from copy import deepcopy
from dataclasses import asdict,dataclass
import hashlib
import json
import struct

from native.current_focus_children_recipe import _IntegratedFocusChildrenRecipe,_path,_class,_instance
from native.current_focus_recipe import _ColdBytes
from native.as3_catalog import decode_slot_rows
from native.current_menu_content import _Project,_digest,PreparedCurrentMenu,_number as project_number
from native.current_menu_probe import VT, number
from native.focus_input_scope import _get_focus_symbol,_body,_bubble_profile
from native.input_route_gate import _input_cfg
from native.ui_input_callback_registry import read_input_callback_registry

_ISSUER=object()


class ProjectionColdUnsupported(ValueError):
    def __init__(self,reason):
        self.reason=reason;super().__init__('projection_cold_'+reason)


def fail(reason):raise ProjectionColdUnsupported(reason)
def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)


@dataclass(frozen=True)
class _RowProjectionTarget:
    index:int
    label:str
    description:str
    as3:int
    traits:int
    display:int
    stable_owner_slot:int
    named_owner_slot:int
    path_to_root:tuple
    _binding_json:str
    _proof_json:str


class _ProjectionColdDescriptor:
    def __init__(self,issuer,*,recipe,context,rows,scope,prepared,context_fingerprint,source_proofs):
        if issuer is not _ISSUER:fail('private_same_cold_issuer_required')
        self._recipe,self._context=recipe,context
        self._rows=tuple(rows);self._scope_json=canonical(scope)
        self._cold_prepared=prepared;self._context_fingerprint=context_fingerprint
        self._source_proofs=tuple(source_proofs);self._retired=False
    def _require_owner(self,session,context):
        if self._retired or context is not self._context:fail('descriptor_retired_or_context_changed')
        self._recipe._require_owner(session,context)
    def retire(self):
        self._retired=True;self._recipe.retire()
    def to_record(self):
        return {'kind':'same_cold_selected_projection_descriptor_research','cold_descriptor_complete':True,
            'current_projection_supported':False,'fresh_selected_input_scope_observed':False,
            'prepared_current_menu_issued':False,'product_eligible':False,'lease_issued':False,
            'public_fresh_result_is_authority':False,'context_fingerprint':self._context_fingerprint,
            'cold_selected_binding_fingerprint':self._cold_prepared.binding_fingerprint,
            'conditional_scope':json.loads(self._scope_json),'source_proofs':deepcopy(list(self._source_proofs)),
            'rows':[{'index':r.index,'label':r.label,'description':r.description,
                'as3':hex(r.as3),'traits':hex(r.traits),'display':hex(r.display),
                'stable_owner_slot':hex(r.stable_owner_slot),'named_owner_slot':hex(r.named_owner_slot),
                'path_to_root':list(map(hex,r.path_to_root)),
                'prospective_binding_sha256':_digest(json.loads(r._binding_json)),
                'proof':json.loads(r._proof_json)} for r in self._rows],
            'required_fresh_program':{'focus_bytes':17,'children_partitions':len(self._rows),
                'text_fields':len(self._recipe._base_recipe._text_refresh.fields),
                'all_remaining_fixed_modules_objects_required':True,
                'same_live_source_context_and_actual_end_required':True,
                'one_shot_private_receipt_and_age_required':True,'host_source_before_after_required':True},
            'enabled':None,'selected':None,'global_modal':None,'object_lifetime':'unknown',
            'actual_input_delivery':None,'new_row_vm_lookup_verified':False}


def _compile_projection_impl(recipe,report,*,context):
    if type(recipe) is not _IntegratedFocusChildrenRecipe:fail('private_integrated_cold_required')
    session=recipe._io.session;recipe._require_owner(session,context)
    base=recipe._base_recipe;io=recipe._io;cold=_ColdBytes(io)
    project=_Project(report,context,session.module_base)
    prepared=project.project()  # Exactly the one actually selected cold row.
    if type(prepared) is not PreparedCurrentMenu or project.scope not in ('supported_help','supported_options'):fail('unsupported_projection_scope')
    controls=project.details['artifacts']['renderer-summary.json']['controls']
    if len(controls)!=len(recipe._children) or len(controls)!=len(base._roster):fail('all_rows_required')
    proofs=[];fixed_coverage={};checked_fixed={}
    for segment in recipe._segments:
        if segment.role=='fixed':
            group=fixed_coverage.setdefault(segment.request[2:],{})
            group.update({segment.request[0]+i:b for i,b in enumerate(segment.expected)})
    def fixed_key(key,expected):
        if io.saved.get(key)!=expected:fail('same_cold_exact_owned_bytes_missing')
        if checked_fixed.get(key)==expected:return key
        group=fixed_coverage.get(key[2:],{})
        if any(group.get(key[0]+i)!=byte for i,byte in enumerate(expected)):fail('scope_or_path_not_preserved_as_fixed')
        checked_fixed[key]=expected
        return key
    def read_fixed(*key):
        if key not in io.saved:fail('exact_original_owner_path_missing')
        raw=io.saved[key];fixed_key(key,raw)
        return raw
    def cover_code(address,raw):
        if cold.get(address,len(raw))!=raw:fail('original_method_body_bytes_disagree')
        end=address+len(raw)
        # Keep original insertion order and test every overlapping
        # owner key. Only the nonintersecting ranges are skipped.
        sources=tuple(k for k in io.saved if k[0]<end and address<k[0]+k[1])
        keys=[]
        for index,byte in enumerate(raw):
            choices=[k for k in sources if k[0]<=address+index<k[0]+k[1] and io.saved[k][address+index-k[0]]==byte]
            chosen=None
            for key in choices:
                try:fixed_key(key,io.saved[key]);chosen=key;break
                except ProjectionColdUnsupported:continue
            if chosen is None:fail('method_source_not_preserved_as_fixed')
            if chosen not in keys:keys.append(chosen)
        return tuple(keys)
    def method_proof(method,name):
        body=method['original_body'];raw=bytes.fromhex(body['code_hex']);address=number(body['code'])
        if (hashlib.sha256(raw).hexdigest()!=body['code_sha256'] or body['exceptions'] or body['trait_count']!=0
                or cold.get(address+len(raw),2)!=b'\0\0'):fail('original_method_tail_or_sha_disagrees')
        keys=cover_code(address,raw+b'\0\0')
        value_keys=()
        if 'value_address' in method:
            value=bytes.fromhex(method['value_hex']);value_keys=cover_code(number(method['value_address']),value)
        record={'name':name,'code_sha256':body['code_sha256'],'code_address':hex(address),
                'fixed_source_keys':[list(k) for k in keys+value_keys]}
        proofs.append(record);return body['code_sha256']
    scope=project.input_scope;gate=project.details['input_route_gate'];named=project.details['named_focus']
    fields=scope['current_fields'];role=next(r for r in base._roles if r.name=='current_focus')
    if set(fields)!={'_currentFocus','_focusLockedGlobally','_focusLockedAbove'}:fail('unclassified_scope_field')
    for name,field in fields.items():
        raw=bytes.fromhex(field['raw_hex']);key=tuple(number(field[k]) for k in ('address',))+(
            len(raw),number(field['owner_slot']),number(field['owner']),field['span'])
        if io.saved.get(key)!=raw:fail('scope_field_raw_not_current_cold')
        if name=='_currentFocus':
            if (key[0],key[1],key[2],key[3])!=(role.address,role.size,role.owner_slot,role.owner) or raw!=role.expected:
                fail('dynamic_getter_field_not_exact_focus_role')
        else:fixed_key(key,raw)
        if gate['current_scope_fields'][name]!=field:fail('conditional_scope_field_not_same_typed_source')
        row=field['binding'];row_raw=bytes.fromhex(row['raw_hex'])
        if cold.get(number(row['row_address']),64)!=row_raw:fail('scope_qname_row_raw_changed')
        decoded,=decode_slot_rows(row_raw,0)
        expected_kind=5 if name=='_focusLockedGlobally' else 3
        node=decoded['name_node'];chars=int.from_bytes(cold.get(node,8),'little')
        length=int.from_bytes(cold.get(node+0x20,4),'little')
        if (decoded['storage_kind']!=expected_kind or decoded['offset_or_index']+key[3]!=key[0]
                or decoded['name_node']!=number(row['name_node']) or
                decoded['namespace_pointer']!=number(row['namespace_pointer']) or
                cold.get(chars,length)!=name.encode('utf-8') or row['name']!=name):
            fail('scope_qname_decoded_row_changed')
        if (number(row['name_node'])!=number(field['runtime_qname']['interned_name']['node']) or
            number(row['namespace_pointer'])!=number(field['runtime_qname']['namespace']['address'])):
            fail('scope_runtime_qname_pointer_changed')
        proofs.append({'name':name,'request':list(key),'raw_sha256':hashlib.sha256(raw).hexdigest(),
                       'metadata_row':row['row_address'],'runtime_qname_sha256':_digest(field['runtime_qname']),
                       'typed_role':'current_focus' if name=='_currentFocus' else 'remaining_fixed'})
    if fields['_focusLockedGlobally']['value'] is not False or scope['propagation_ceiling'] is not None:
        fail('lock_or_nonnull_ceiling_outside_initial_contract')
    getter=scope['current_methods']['getFocus'];bubble=scope['current_methods']['bubbleInputThroughFocusChain']
    _get_focus_symbol(getter);body,code,_rows=_body(bubble);_bubble_profile(body,code)
    for key in ('value_address','value_hex'):
        if getter[key]!=named['methods']['getFocus'][key]:fail('named_and_scope_getter_changed')
    getter_sha=method_proof(getter,'getFocus');bubble_sha=method_proof(bubble,'bubbleInputThroughFocusChain')
    if gate['current_bubble_method']['original_body']['code_sha256']!=bubble_sha:fail('gate_bubble_changed')
    input_method=gate['current_receiver']['method'];cfg=_input_cfg(input_method)
    if cfg['code_sha256']!=gate['original_cfg']['code_sha256']:fail('input_cfg_changed')
    input_sha=method_proof(input_method,'onInputButton')
    enabled=gate['enabled'];enabled_key=(number(enabled['address']),1,number(enabled['owner_slot']),number(enabled['expected_owner']),4094)
    fixed_key(enabled_key,b'\1')
    # Reparse the native Resource callback graph from exact original owned keys.
    registry_keys=[]
    def registry_read(*key):
        raw=read_fixed(*key);registry_keys.append(key);return raw
    registry=read_input_callback_registry(registry_read,build_id=context.build_id,module_base=session.module_base,
        resource=project.owner['resource'],owner_slot=project.owner['resource_owner_slot'])
    callback=registry['methods']['OnInputButton']['callbacks']
    if len(callback)!=1:fail('callback_not_unique')
    for key in ('node','owner_slot','node_raw_hex','value_address','payload_raw'):
        if callback[0][key]!=gate['callback'][key]:fail('callback_raw_owner_changed')
    proofs.append({'name':'current_resource_callback_registry','fixed_source_keys':[list(k) for k in dict.fromkeys(registry_keys)]})
    invariants={name:deepcopy(project.binding[name]) for name in ('focus_manager','input_scope','conditional_route','visible_vector')}
    if set(project.binding)!={'named_focus_owner','focus_manager','focus_display_path','input_scope',
                             'conditional_route','visible_vector','control','label_source','label_binding_rows',
                             'description_source','description_binding_rows'}:
        fail('unclassified_existing_project_binding')
    rows=[];current_index=base._observation['index_zero_based']
    for index,(control,partition,roster) in enumerate(zip(controls,recipe._children,base._roster)):
        item=project.item(control,wanted='components::HMenuGlowButton')
        if tuple(item[k] for k in ('as3','traits','display','owner_slot'))!=tuple(roster[k] for k in ('as3','traits','display','slot')):
            fail('row_not_exact_current_roster')
        if _class(io,item['traits'])['qualified_name']!='components::HMenuGlowButton':fail('row_class_raw_changed')
        native_identity={k:hex(item[k]) for k in ('as3','traits','display','owner_slot')}
        _instance(io,native_identity,roster['slot'])
        native_keys=[(item['as3']+offset,8,roster['slot'],item['as3'],0x90) for offset in (0,0x28,0x88)]
        native_keys.extend((item['display']+offset,size,item['as3']+0x88,item['display'],0xe8)
                           for offset,size in ((0,8),(0x38,8),(0x6a,4)))
        flags=io.saved[native_keys[-1]];native_keys.append((item['display']+flags[3]*4,32,item['as3']+0x88,item['display'],0x500))
        for key in native_keys:read_fixed(*key)
        for offset,value in ((0x28,item['traits']),(0x88,item['display'])):
            key=(item['as3']+offset,8,roster['slot'],item['as3'],0x90);read_fixed(*key)
            if io.saved[key]!=struct.pack('<Q',value):fail('stable_row_identity_changed')
        # Native path parser uses exactly this cold's real owner slots. Every
        # resulting row/root guard is independently covered by remaining fixed.
        path_io=type('ColdPath',(),{'saved':io.saved,'session':session})()
        path=_path(path_io,item['display'],item['as3']+0x88,project.root['display'])
        # display_owner_slot means THIS parent's actual native child-array slot,
        # not any other alias that happens to reach the same DisplayObject.
        membership_parent=path[1]
        membership_header=(membership_parent+0xd8,16,item['display']+0x38,membership_parent,0xe8)
        member_array,member_count=struct.unpack('<QQ',read_fixed(*membership_header))
        membership_array=(member_array,member_count*16,membership_parent+0xd8,member_array,member_count*16)
        member_raw=read_fixed(*membership_array)
        matches=[i for i in range(member_count) if int.from_bytes(member_raw[i*16:i*16+8],'little')==item['display']]
        if len(matches)!=1:fail('row_display_membership_not_unique')
        display_index=matches[0];display_slot=member_array+display_index*16
        element=project.details['artifacts']['renderer-summary.json']['logical_renderer_vector']['elements'][index]
        if (item.get('display_owner_slot')!=display_slot or
                type(control.get('display_child_index')) is not int or control['display_child_index']!=display_index or
                type(element.get('display_child_index')) is not int or element['display_child_index']!=display_index or
                project_number(element.get('display_owner_slot'),'vector_display_owner_invalid')!=display_slot):
            fail('reported_display_owner_or_index_not_actual_membership')
        membership_guards=[(item['display']+offset,size,display_slot,item['display'],0xe8)
                           for offset,size in ((0,8),(0x38,8),(0x6a,4))]
        for key in membership_guards:read_fixed(*key)
        if cold.get(display_slot,8)!=struct.pack('<Q',item['display']):fail('display_owner_pointer_not_its_row')
        # _path only reads saved keys; collect the fixed proof by a same-key
        # walk rather than substituting the old focus's path or named slot.
        path_proofs=[];current=item['display'];slot=item['as3']+0x88
        for parent in path[1:]:
            for offset,size in ((0,8),(0x38,8),(0x6a,4)):
                k=(current+offset,size,slot,current,0xe8);read_fixed(*k);path_proofs.append(k)
            header=(parent+0xd8,16,current+0x38,parent,0xe8);raw=read_fixed(*header)
            array,count=struct.unpack('<QQ',raw);array_key=(array,count*16,parent+0xd8,array,count*16)
            read_fixed(*array_key);path_proofs.extend([header,array_key]);slot=current+0x38;current=parent
        text_sources=[];binding_rows=[]
        for field,name in (('label','labelField'),('description','descriptionField')):
            source=project.text_source(control[field+'_source'],owner=item,named_fields=('_skin',name))
            project.late_text(control,field,source)
            tail=source['path'][source['path'].index(item['display']):]
            if tail!=path:fail('row_text_path_tail_not_its_own_focus_path')
            nodes=control[field+'_source']['named_path'];skin=source['bindings'][0][1]
            ids=(project.owned_named_reference(nodes[0]['binding'],item,skin),
                 project.owned_named_reference(nodes[1]['binding'],skin,source['text']))
            original=partition.provenance[1 if field=='label' else 2]
            if original['role']!=field or original['path_to_root']!=list(map(hex,source['path'])):
                fail('text_not_same_integrated_partition')
            document_key=tuple(original['document_key'])
            matches=[f for f in base._text_refresh.fields if f.document_key==document_key]
            if len(matches)!=1 or matches[0].text!=control[field]:fail('row_text_not_original_exact_recipe')
            text_sources.append(source);binding_rows.append(ids)
        named_item={k:v for k,v in item.items() if k!='display_owner_slot'};named_item['owner_slot']=role.address
        binding={**invariants,'named_focus_owner':named_item,'focus_display_path':path,
                 'control':item,'label_source':text_sources[0],'label_binding_rows':binding_rows[0],
                 'description_source':text_sources[1],'description_binding_rows':binding_rows[1]}
        # Prospective fingerprints are static hypotheses; no PreparedCurrentMenu
        # is constructed for an unselected row and no report fields are edited.
        if index==current_index and binding!=project.binding:fail('existing_selected_binding_parity_failed')
        envelope={'scope':project.scope,'current':binding,'context_texts':(('description',control['description']),),
            'displayed_value':project.displayed_value,'expanded':project.expanded,'numeric_range':project.numeric_range,
            'position_scope':prepared.content.position_scope}
        if index==current_index and _digest(envelope)!=prepared.binding_fingerprint:fail('existing_selected_fingerprint_parity_failed')
        rows.append(_RowProjectionTarget(index,control['label'],control['description'],item['as3'],item['traits'],item['display'],
            roster['slot'],role.address,path,canonical(envelope),canonical({'row_root_fixed_keys':[list(k) for k in path_proofs],
                'row_native_identity_and_bridge_keys':[list(k) for k in native_keys],
                'display_membership':{'parent':membership_parent,'actual_index':display_index,'actual_owner_slot':display_slot,
                    'header_key':list(membership_header),'array_key':list(membership_array),
                    'guard_keys':[list(k) for k in membership_guards]},
                'label_document_key':partition.provenance[1]['document_key'],'description_document_key':partition.provenance[2]['document_key']})))
    scope_record={'manager':invariants['focus_manager'],'conditional_route':invariants['conditional_route'],
        'rule':scope['snapshot_rule'],'logical_chain_scope':scope.get('logical_chain_scope'),
        'locked_globally':False,'propagation_ceiling':None,'current_focus_role_slot':hex(role.address),
        'get_focus_sha256':getter_sha,'bubble_sha256':bubble_sha,'on_input_sha256':input_sha,
        'condition':'if_current_onInputButton_executes_and_event_is_not_default_prevented',
        'all_new_selected_reference_and_scope_values_require_fresh_private_binding':True}
    descriptor=_ProjectionColdDescriptor(_ISSUER,recipe=recipe,context=context,rows=rows,scope=scope_record,
        prepared=prepared,context_fingerprint=prepared.context_fingerprint,source_proofs=proofs)
    descriptor._require_owner(session,context);return descriptor


def compile_projection_cold(recipe,report,*,context):
    try:return _compile_projection_impl(recipe,report,context=context)
    except ProjectionColdUnsupported:raise
    except (KeyError,IndexError,TypeError,ValueError,AttributeError,struct.error) as error:
        raise ProjectionColdUnsupported('source_or_shape_rejected:'+type(error).__name__) from error
