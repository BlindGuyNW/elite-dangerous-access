"""Private source-bound literal metadata extension. No JSON capability loader.

The four bytes at +24 are opaque. This gives them no native meaning and no
product eligibility. All other source bytes and ownership stay protected.
"""
from collections import defaultdict,Counter
from bisect import bisect_left,bisect_right
from dataclasses import dataclass
import hashlib,json,struct
from native.as3_catalog import decode_slot_rows,qualified_class_name,BUILD_ID
from native.current_focus_runtime_dependencies import _RuntimeDependencies

_ISSUER=object()
class LiteralMetadataUnsupported(ValueError):pass
def fail(reason):raise LiteralMetadataUnsupported('literal_metadata_'+reason)
def number(v):
    if type(v)is int:return v
    if type(v)is str:return int(v,0)
    fail('integer_required')
def overlap(a,b):return a[0]<b[1] and b[0]<a[1]
def owned(io,key):
    v=io.saved.get(key)
    if type(v)is not bytes or len(v)!=key[1]:fail('exact_owned_source_missing')
    return v

@dataclass(frozen=True)
class _Literal:
    node:int
    owners:tuple
    header:bytes
    char_key:tuple|None
    literal:bytes
    parser_proofs_json:str

@dataclass(frozen=True)
class _Definition:
    issuer:object
    runtime:object
    original:object
    context:object
    roles:tuple
    unsupported_json:str
    role_snapshot:tuple

def _role_snapshot(roles):
    if type(roles)is not tuple or any(type(r)is not _Literal for r in roles):fail('role_types_changed')
    snapshot=[]
    for r in roles:
        if (type(r.node)is not int or type(r.owners)is not tuple or type(r.header)is not bytes or len(r.header)!=40
            or type(r.literal)is not bytes or type(r.parser_proofs_json)is not str
            or any(type(k)is not tuple or len(k)!=5 or any(type(v)is not int for v in k) for k in r.owners)
            or r.char_key is not None and (type(r.char_key)is not tuple or any(type(v)is not int for v in r.char_key))):fail('role_fields_changed')
        # Exact tuple/int validation above makes these retained fields immutable.
        # Recheck every role field on each call; do not cache mutable roles.
        snapshot.append((r.node,r.owners,r.header,r.char_key,r.literal,r.parser_proofs_json))
    return tuple(snapshot)

def _same_sealed_tuple(actual, expected):
    """Compare exact primitives from an already validated immutable snapshot."""
    if actual is expected:
        return True
    if type(actual) is not type(expected):
        return False
    if type(expected) is not tuple:
        return actual == expected
    return len(actual) == len(expected) and all(
        _same_sealed_tuple(value, original) for value, original in zip(actual, expected))


def _roles_match(roles, snapshot):
    if type(roles) is not tuple or len(roles) != len(snapshot):
        return False
    for role, (node, owners, header, char_key, literal, proof) in zip(roles, snapshot):
        # The role record itself is revisited. Only the already validated
        # immutable owner/character tuples can take the identity shortcut.
        if (type(role) is not _Literal or type(role.node) is not int or role.node != node
                or type(role.header) is not bytes or role.header != header
                or type(role.literal) is not bytes or role.literal != literal
                or type(role.parser_proofs_json) is not str or role.parser_proofs_json != proof
                or role.owners is not owners and not _same_sealed_tuple(role.owners, owners)
                or role.char_key is not char_key and not _same_sealed_tuple(role.char_key, char_key)):
            return False
    return True


@dataclass(frozen=True)
class _LiteralMetadata:
    _issuer:object
    _runtime:object
    _original:object
    _context:object
    _roles:tuple
    _unsupported_json:str
    _definition:object
    def _require_owner(self,session,context):
        d=self._definition
        if (self._issuer is not _ISSUER or type(d)is not _Definition or d.issuer is not _ISSUER
            or self._runtime is not d.runtime or self._original is not d.original or self._context is not d.context
            or self._roles is not d.roles or self._unsupported_json is not d.unsupported_json
            or not _roles_match(self._roles,d.role_snapshot)
            or self._runtime._original is not self._original or context is not self._context):fail('composition_changed')
        self._runtime._require_owner(session,context)
        for r in self._roles:
            for key in r.owners:
                if owned(self._original._io,key)!=r.header:fail('cold_header_changed')
            if r.char_key is not None and owned(self._original._io,r.char_key)!=r.literal:fail('cold_literal_changed')
    def retire(self):self._runtime.retire()
    @property
    def _retired(self):return self._runtime._retired
    @property
    def _io(self):return self._original._io
    @property
    def owner_count(self):return sum(len(r.owners) for r in self._roles)
    def to_record(self):
        r=self._runtime.to_record()
        r.update(kind='private_literal_opaque_metadata_composition_research',literal_metadata_extension=True,
            literal_metadata_source={'physical_literal_nodes':len(self._roles),'owned_full40_roles':self.owner_count,
                'opaque_owned_bytes':self.owner_count*4,'fixed_header_owned_bytes':self.owner_count*36,
                'opaque_native_meaning_verified':False,'literal_does_not_remove_protection_records':True,
                'unsupported':json.loads(self._unsupported_json),
                'roles':[{'node':hex(x.node),'owners':[list(k) for k in x.owners],
                    'literal_utf8':x.literal.decode('utf8'),'header_sha256':hashlib.sha256(x.header).hexdigest(),
                    'parser_proofs':json.loads(x.parser_proofs_json)} for x in self._roles]})
        return r

def _collect(runtime,report):
    """Rebuild typed source paths, never load an offline inventory."""
    return _collect_literals(runtime._io, report['candidates'][0]['details'])


def _collect_literals(io, details, *, method_names_only=False):
    known=defaultdict(list);values=set();skipped=[]
    # Retain original key order for each exact owner tuple. The index
    # is local to this compile and stores no source byte values.
    row_sources=defaultdict(list)
    address_size=defaultdict(list)
    slot_owner=defaultdict(list)
    for key in io.saved:
        row_sources[key[2:]].append(key)
        address_size[key[:2]].append(key)
        slot_owner[key[2:4]].append(key)
    def add(node,slot,text,parser,proof,*,with_hash=False,hash24=None):
        if type(text)is not str or not text or '\0'in text:fail('literal_shape')
        key=(node,40,slot,node,40)
        h=owned(io,key);data=int.from_bytes(h[:8],'little');n=struct.unpack_from('<I',h,32)[0]
        if not 1<=n<=256 or data<=0 or data+n>=1<<47 or n!=len(text.encode('utf8')):fail('literal_bounds')
        ck=(data,n,node,data,n);body=owned(io,ck)
        if body!=text.encode('utf8'):fail('literal_body_disagrees')
        if with_hash and (type(hash24)is not int or hash24!=struct.unpack_from('<I',h,28)[0]&0xffffff):fail('literal_hash_disagrees')
        known[key].append((body,ck,{'parser':parser,'source':proof,
            'consumed_header_ranges':[[0,8],[32,36]]+([[28,32]] if with_hash else [])}))

    def catalog(v,path):
        instance,traits=number(v['instance']),number(v['traits'])
        owners=[k for k in address_size.get((instance+0x28,8),()) if k[3] in (instance,instance|1,instance|2)
            and int.from_bytes(io.saved[k],'little')==traits]
        if not owners:fail('catalog_instance_traits_source_missing')
        vptrs=[io.saved[k][traits-k[0]:traits-k[0]+8] for k in slot_owner.get((instance+0x28,traits),())
            if k[0]<=traits<traits+8<=k[0]+k[1]]
        typed=bool(vptrs) and all(raw==struct.pack('<Q',io.session.module_base+0x04dfc0b0) for raw in vptrs)
        if not typed:skipped.append({'path':path,'reason':'custom_InstanceTraits_type_not_in_this_source_scope'})
        parent=None
        for ci,c in enumerate(v['containers']):
            a,rows,count,base=(number(c[k]) for k in ('address','slot_array','own_count','base_index'))
            if not 0<=count<=4096 or not 0<=base<=4096 or count+base>4096:fail('catalog_count_bounds')
            if ci==0:
                if a!=traits+0x28:fail('catalog_root_disagrees')
                hk=(a,32,instance+0x28,traits,0x48)
            else:
                if a!=parent:fail('catalog_parent_disagrees')
                hk=(a,32,previous+8,a,32)
            raw=owned(io,hk)
            if struct.unpack('<4Q',raw)!=(base,number(c['parent_container']),rows,count):fail('catalog_header_disagrees')
            parent,previous=number(c['parent_container']),a
            all_rows=b''.join(owned(io,(rows+off,min(4096,count*64-off),a+16,rows,count*64)) for off in range(0,count*64,4096))
            decoded_rows=decode_slot_rows(all_rows,base)
            relative=[r.get('relative_index') for r in c['slots']]
            if (any(type(x)is not int for x in relative) or len(set(relative))!=len(relative)
                or type(c.get('retained_count'))is not int or c['retained_count']!=len(relative)
                or not {r['relative_index'] for r in decoded_rows if r['storage_kind']<11}<=set(relative)):
                fail('data_slot_coverage_missing_or_duplicate')
            # Value ownership is derived from every raw data slot, irrespective
            # of mutable report rows/values. A report omission cannot turn an
            # instance's string value into a metadata-name role.
            for source_row in decoded_rows:
                if source_row['storage_kind']!=9:continue
                at=instance+source_row['offset_or_index']
                for k in address_size.get((at,8),()):
                    if k[3] in (instance,instance|1,instance|2):
                        node=int.from_bytes(io.saved[k],'little');key=(node,40,at,node,40)
                        if key in io.saved:values.add(key)
            for r in c['slots']:
                address=number(r['row_address']);rel=number(r['relative_index']);data=bytes.fromhex(r['raw_hex'])
                if len(data)!=64 or not 0<=rel<count or address!=rows+rel*64:fail('slot_row_bounds')
                chunks=[io.saved[k][address-k[0]:address-k[0]+64]
                    for k in row_sources.get((a+16,rows,count*64),())
                    if k[0]<=address<address+64<=k[0]+k[1]]
                if not chunks or any(x!=data for x in chunks):fail('slot_row_source_disagrees')
                decoded,=decode_slot_rows(data,base+rel)
                for field in ('index','next_index','flags','storage_kind','offset_or_index'):
                    if type(r.get(field))is not int or r[field]!=decoded[field]:fail('slot_row_metadata_disagrees')
                if decoded['name_node']!=number(r['name_node']) or decoded['namespace_pointer']!=number(r['namespace_pointer']):fail('slot_name_or_namespace_disagrees')
                if decoded['name_node'] and typed and (not method_names_only or decoded['storage_kind']==11):
                    add(decoded['name_node'],address,r['name'],'catalog_slots.string',
                        {'path':path,'row_address':hex(address),'row_sha256':hashlib.sha256(data).hexdigest()})
        if parent:fail('catalog_chain_incomplete')

    def walk(v,path):
        if isinstance(v,dict):
            if v.get('kind')=='as3_slot_catalog':catalog(v,path)
            if all(k in v for k in ('qualified_name','name','namespace','traits')):
                traits=number(v['traits']);matched=False
                for key in address_size.get((traits,8),()):
                    if key[3:]!=(traits,0xe8):continue
                    try:actual=qualified_class_name(lambda *k:owned(io,k),build_id=BUILD_ID,
                        module_base=io.session.module_base,traits=traits,traits_owner_slot=key[2])
                    except (ValueError,KeyError):continue
                    if actual!=v:fail('class_source_disagrees')
                    links=owned(io,(traits+0xd8,16,key[2],traits,0xe8));node=int.from_bytes(links[8:],'little')
                    add(node,traits+0xe0,v['name'],'qualified_class_name.text',{'path':path,'traits':hex(traits)})
                    matched=True;break
                if not matched:fail('class_source_missing')
            # DomainReader-only report structures remain unclassified. Their
            # root/domain/QName graph is not reconstructed by this compiler.
            for key,value in v.items():walk(value,path+'/'+str(key))
        elif isinstance(v,list):
            for i,value in enumerate(v):walk(value,path+'/'+str(i))
    if method_names_only:
        catalog(details, '/candidates/0/details/input_route/root_methods/catalog')
    else:
        walk(details,'/candidates/0/details')
    return known,values,skipped

def _literal_word_index(nodes,footprints):
    """Call-local exact intersections; preserve every original record/order.

    A word is [node+24,node+28). This selects candidates only; callers still
    execute the original source, alias and protection-counter predicates.
    No index survives compile_literal_metadata or replaces its owner guards.
    """
    nodes=tuple(nodes);words=tuple(node+24 for node in nodes)
    buckets={node:[] for node in nodes}
    for interval,value in footprints:
        begin,end=interval
        for i in range(bisect_right(words,begin-4),bisect_left(words,end)):
            buckets[nodes[i]].append(value)
    return {node:tuple(values) for node,values in buckets.items()}

def compile_literal_metadata(runtime,report,context):
    if type(runtime)is not _RuntimeDependencies:fail('exact_runtime_source_required')
    runtime._require_owner(runtime._io.session,context)
    original=runtime._original;io=original._io
    if (type(report)is not dict or report.get('complete')is not True or report.get('build_id')!=BUILD_ID
        or type(report.get('request_count'))is not int or report['request_count']!=original._source_count
        or report.get('packet_end',{}).get('packet_id')!=original._fence.baseline_packet_id
        or report.get('game')!=io.session.game):fail('same_cold_report_required')
    try:known,values,skipped=_collect(runtime,report)
    except (KeyError,TypeError,ValueError,OverflowError) as error:
        if isinstance(error,LiteralMetadataUnsupported):raise
        fail('source_structure_unsupported:'+type(error).__name__)
    nodes=defaultdict(list)
    for key in io.saved:
        if key[1]==40 and key[0]==key[3] and key[4]==40:nodes[key[0]].append(key)
    # Existing owner guards validate the live source before and after this
    # call. Keep only key/interval selection locally; raw values remain live
    # owned(io,key) reads and no source capability is cached or reissued here.
    ordered_nodes=tuple(sorted(nodes))
    data_hits=_literal_word_index(ordered_nodes,(((k[0],k[0]+k[1]),k) for k in io.saved))
    owner_hits=_literal_word_index(ordered_nodes,(((k[2],k[2]+8),k) for k in io.saved))
    protected_hits=_literal_word_index(ordered_nodes,((interval,interval) for interval in original._protected))
    roles=[];unsupported=list(skipped)
    for node,keys in sorted(nodes.items()):
        keys=tuple(sorted(keys));word=(node+24,node+28);reasons=[]
        if any(not known.get(k) for k in keys):reasons.append('unclassified_full40_owner')
        if any(k in values for k in keys):reasons.append('value_string')
        for k in data_hits[node]:
            if k not in keys or not known.get(k):reasons.append('nonliteral_read_overlap')
        for k in owner_hits[node]:reasons.append('owner_slot_overlap')
        for ob in original._objects:
            if any(overlap(x,word) for x in ((ob.address,ob.address+8),)+tuple((ob.address+o,ob.address+o+n) for o,n in ob.fields)):reasons.append('object_vptr_or_field_overlap')
        if any(overlap((io.session.module_base+k[0],io.session.module_base+k[0]+k[1]),word) for k in io.modules):reasons.append('module_overlap')
        for r in original._base_recipe._roles:
            if overlap((r.address,r.address+r.size),word) or overlap((r.owner_slot,r.owner_slot+8),word):reasons.append('focus_overlap')
        for p in original._children:
            for r in p.recipe._roles:
                k=r.old_request
                if overlap((k[0],k[0]+k[1]),word) or overlap((k[2],k[2]+8),word):reasons.append('children_overlap')
        if any(overlap((k[0],k[0]+k[1]),word) or overlap((k[2],k[2]+8),word) for k in original._base_recipe._text_refresh.dynamic_keys):reasons.append('text_overlap')
        if any(overlap(interval,word) for interval in original._base_recipe._text_refresh.baseline_other_exact_ranges):reasons.append('text_exact_overlap')
        if any(overlap((k[0],k[0]+k[1]),word) or overlap((k[2],k[2]+8),word) for k,_ in runtime._source_keys):reasons.append('runtime_overlap')
        allowance=Counter((k[0],k[0]+k[1]) for k in keys if known.get(k))
        for interval in protected_hits[node]:
            if allowance[interval]:allowance[interval]-=1
            else:reasons.append('other_protected_role_overlap')
        if any(allowance.values()):reasons.append('literal_protection_record_missing')
        if len({io.saved[k] for k in keys})!=1:reasons.append('baseline_alias_disagreement')
        uses=[u for k in keys for u in known.get(k,())]
        if len({u[0] for u in uses})!=1 or len({u[1] for u in uses})!=1:reasons.append('literal_alias_disagreement')
        if reasons:unsupported.append({'node':hex(node),'reasons':sorted(set(reasons))});continue
        body,ck,_=uses[0]
        roles.append(_Literal(node,keys,owned(io,keys[0]),ck,body,json.dumps([u[2] for u in uses],sort_keys=True)))
    if not roles:fail('no_classified_literals')
    roles=tuple(roles);unsupported_json=json.dumps(unsupported,sort_keys=True)
    definition=_Definition(_ISSUER,runtime,original,context,roles,unsupported_json,_role_snapshot(roles))
    cap=_LiteralMetadata(_ISSUER,runtime,original,context,roles,unsupported_json,definition)
    cap._require_owner(io.session,context)
    return cap

class _LiteralRun:
    """One packet's observed values; not an issuer or a serializable loader."""
    def __init__(self,cap,program):
        if type(cap)is not _LiteralMetadata or cap._issuer is not _ISSUER:fail('private_source_required')
        self.cap=cap;self.by_key={k:r for r in cap._roles for k in r.owners}
        if len(self.by_key)!=cap.owner_count:fail('duplicate_owner')
        self.observed=[];self.current={};self.changed=();self.late_done=0
        self.io=None;self.packet=None;self._late_started=False;self._recorded=False
        seen=set();chars={r.char_key:r.literal for r in cap._roles if r.char_key is not None}
        char_seen=set();self.program=[]
        for kind,args,expected,size,role in program:
            if kind=='read' and args in self.by_key:
                r=self.by_key[args]
                if role!='fixed' or expected!=r.header or args in seen:fail('program_header_coverage_disagrees')
                seen.add(args);role='literal_header_opaque4'
            if kind=='read' and args in chars:
                if role!='fixed' or expected!=chars[args]:fail('literal_character_program_changed')
                char_seen.add(args)
            self.program.append((kind,args,expected,size,role))
        if seen!=set(self.by_key) or char_seen!=set(chars):fail('program_source_coverage_missing')
    def bind(self,io,packet,context):
        from native.module_watch import ModuleWatchReads
        if (self.io is not None or type(io)is not ModuleWatchReads or io is self.cap._io
            or io.session is not self.cap._io.session or context is not self.cap._context
            or type(packet)is not int or packet<=0 or io.session.packet_id!=packet):fail('fresh_io_or_packet_disagrees')
        self.io,self.packet=io,packet
    def check_packet(self):
        if (self.io is None or self.io.session.packet_id!=self.packet or self.cap._retired
            or self.cap._original._fence.retired or self.cap._io.count!=self.cap._original._source_count):fail('packet_or_source_changed')
    def observe(self,key,value):
        self.check_packet()
        r=self.by_key.get(key)
        if r is None or key in self.observed or type(value)is not bytes or len(value)!=40:fail('forward_owner_missing_or_duplicate')
        if value[:24]!=r.header[:24] or value[28:]!=r.header[28:]:fail('fixed36_changed')
        opaque=value[24:28]
        if self.current.setdefault(r.node,opaque)!=opaque:fail('current_alias_disagreement')
        self.observed.append(key)
    def finalize(self):
        self.check_packet()
        if len(self.observed)!=len(self.by_key) or set(self.observed)!=set(self.by_key):fail('forward_owner_coverage_missing')
        self.changed=tuple(k for k in reversed(self.observed) if self.current[self.by_key[k].node]!=self.by_key[k].header[24:28])
        return len(self.changed)
    def late(self,io):
        self.check_packet()
        if io is not self.io or self._late_started:fail('late_io_or_reuse')
        self._late_started=True
        for key in self.changed:
            if self.late_done>=len(self.changed):fail('late_duplicate')
            node,n,slot,owner,span=key
            value=io.read(node+24,4,slot,owner,span)
            if value!=self.current[node]:fail('late_opaque_changed')
            self.late_done+=1
        if self.late_done!=len(self.changed):fail('late_owner_coverage_missing')
    def record(self,end):
        if (self.io is None or self._recorded or self.io.session.packet_id is not None
            or type(end)is not dict or type(end.get('packet_id'))is not int or type(end.get('commands'))is not int
            or end.get('packet_id')!=self.packet or end.get('commands')!=self.io.count
            or end.get('validated')is not True or end.get('pending')is not False
            or not self._late_started or self.late_done!=len(self.changed)):fail('late_record_incomplete')
        self._recorded=True
        changed_nodes={self.by_key[k].node for k in self.changed}
        return {'extension':'literal_header_opaque4_v1','classified_nodes':len(self.cap._roles),
            'classified_owned_full40_reads':self.cap.owner_count,'classified_opaque_owned_bytes':4*self.cap.owner_count,
            'preserved_fixed_header_owned_bytes':36*self.cap.owner_count,'changed_nodes':len(changed_nodes),
            'changed_owned_aliases':len(self.changed),'late_owned4_reads':self.late_done,
            'all_unchanged_opaque_words_late_rechecked':False,'other36_or_characters_new_late_recheck_claimed':False,
            'opaque_native_meaning_verified':False,'all_classified_literal_header40_bytes_cold_equal':not changed_nodes,
            'values':[{'node':hex(r.node),'literal_utf8':r.literal.decode('utf8'),'opaque4_hex':self.current[r.node].hex(),
                'verification':'forward_native_double_and_changed_owner_late4' if r.node in changed_nodes else 'original_forward_native_double_and_owner_end',
                'owned_aliases':len(r.owners)} for r in self.cap._roles]}

def refresh_literal_metadata(recipe,session,context,**kwargs):
    if type(recipe)is not _LiteralMetadata:fail('private_composition_required')
    from native.current_focus_children_refresh import refresh_focus_children
    return refresh_focus_children(recipe._original,session,context,_runtime_dependencies=recipe._runtime,
        _literal_metadata=recipe,**kwargs)
