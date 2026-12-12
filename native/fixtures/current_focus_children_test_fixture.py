"""Invented fresh memory only; private full compiler construction is NOT live proof."""
from contextlib import contextmanager
from types import SimpleNamespace
import struct
from native.current_focus_recipe import _CurrentFocusRecipe, _ISSUER, _Role, _Segment
from native.current_focus_children_recipe import _IntegratedFocusChildrenRecipe, _ChildrenPartition, _ISSUER as GROUP_ISSUER
from native.current_children_recipe import _compile_owned_children, _NamedSkin, _RequiredWrapper, _node_requests
from native.current_read_fence import CurrentReadFence, _Object
from native.current_text_fence import CurrentTextFence, _Field, _Paragraph, current_text_exact_ranges
from native.module_watch import ModuleWatchReads
from native.current_menu_probe import Limits, VT
from native.as3_catalog import BUILD_ID
from elite_access.product_provider import ProductContext
from native.current_focus_children_refresh import PENDING, ENDED

class SyntheticSession:
    max_pipeline_reads = 16

    def __init__(self):
        self.game = {'pid': 7, 'creation': 8, 'path': 'C:/synthetic/game.exe'}
        self.module_base, self.module_size, self.build_id = 0x10000000, 0x100000, BUILD_ID
        self.packet_id, self.command_id = None, 0
        self.connection_failed, self.closed = False, False
        self.memory, self.calls, self.anchors = {}, [], {}
        self.now, self.phase, self.hook = 0.0, '', lambda: None
        self.bad_end, self.bad_begin, self.owner_on_read = False, False, False
        self.pipeline_batches = 0
        self.pending_commands=0;self._pipelined=None;self.ends=0

    def write(self, address, raw):
        self.memory.update({address + i: b for i, b in enumerate(raw)})

    def q(self, address, value):
        self.write(address, struct.pack('<Q', value))

    def raw(self, address, size):
        return bytes(self.memory[address+i] for i in range(size))

    def identity(self):
        return {'pid': 7, 'creation_filetime': '8', 'build_id': BUILD_ID}

    def begin(self, count, ms):
        assert self.packet_id is None and ms in (750,1000) and count <= 12000
        self.command_id += 1
        self.packet_id = self.command_id
        self.first = self.command_id + 1
        self.limit, self.count, self.anchors = count, 0, {}
        self.pending_commands=0
        return {**self.identity(), 'packet_id': self.packet_id, 'pending': True, 'validated': False,
            'max_commands':count,'max_elapsed_ms':ms,
            'mapping_validation': 'bad' if self.bad_begin else PENDING}

    def call(self, kind, args):
        assert self.packet_id is not None and self.count < self.limit
        self.command_id += 1
        self.count += 1
        self.pending_commands+=1
        self.calls.append((self.phase, kind, args))
        self.hook()

    def read(self, address, size, slot, owner, span):
        self.call('read', (address, size, slot, owner, span))
        if self.owner_on_read:
            raise ValueError('synthetic_owner_changed')
        assert self.raw(slot, 8) == struct.pack('<Q', owner), ('owner', hex(slot), hex(owner))
        assert self.anchors.setdefault(slot, owner) == owner
        assert owner <= address and address + size <= owner + span
        return self.raw(address, size)

    def module_read(self, rva, size):
        self.call('module', (rva, size))
        return self.raw(self.module_base + rva, size)

    def object_fields(self, address, vt, fields):
        self.call('object', (address, vt, fields))
        assert self.raw(address, 8) == struct.pack('<Q', self.module_base + vt)
        return {(off, size): self.raw(address + off, size) for off, size in fields}

    def end(self):
        self.hook()
        assert all(self.raw(slot, 8) == struct.pack('<Q', owner) for slot, owner in self.anchors.items())
        packet = self.packet_id
        self.command_id += 1
        self.packet_id = None
        self.ends+=1
        return {**self.identity(), 'packet_id': packet, 'commands': self.count,
            'first_command_id': self.first, 'last_command_id': self.command_id-1,
            'validated': not self.bad_end, 'pending': False, 'mapping_validation': ENDED,
            'anchor_validation': 'per_request_and_end', 'identity_and_file_verified_at_end': True,
            'atomic_snapshot': False, 'aba_excluded': False}

    @contextmanager
    def pipeline_reads(self, requests):
        # Ordering/batching fixture; no process, wire or concurrent I/O.
        self.pipeline_batches += 1
        yield True

def fixture():
    session = SyntheticSession()
    context = ProductContext(BUILD_ID, 'synthetic', 1, 7, 8, 'C:/synthetic/game.exe')
    roles, segments, roster, saved = [], [], [], {}
    def add(address, raw, slot, owner, span, role='fixed'):
        key = (address, len(raw), slot, owner, span)
        session.q(slot, owner)
        session.write(address, raw)
        segments.append(_Segment(key, raw, role))
        saved[key] = raw
    def dynamic(name, address, raw, slot, owner, span):
        roles.append(_Role(name, address, len(raw), raw, slot, owner, 0x60000,
            (('source', 'synthetic compiler fixture'),)))
        add(address, raw, slot, owner, span, name)
    dynamic('current_focus', 0x30100, struct.pack('<Q', 0x10000), 0x7000, 0x30000, 0x1000)
    add(0x30108, b'PADDING-EXACT-123', 0x7000, 0x30000, 0x1000)
    dynamic('focused_index', 0x40100, struct.pack('<i', 0), 0x7010, 0x40000, 0x1000)
    for i in range(5):
        s, t, d, slot = 0x10000+i*0x1000, 0x50000, 0x20000+i*0x1000, 0x8000+i*32
        roster.append({'as3': s, 'traits': t, 'display': d, 'slot': slot})
        add(s+0x28, struct.pack('<Q', t), slot, s, 0x90)
        add(s+0x88, struct.pack('<Q', d), slot, s, 0x90)
        dynamic('onehot:'+str(i), s+0x100, bytes([int(i==0)]), slot, s, 0x1000)
    add(0x60000, b'METADATA-ROW', 0x7020, 0x60000, 0x100)
    add(0x60100, struct.pack('<QQ',0xc0000,13), 0x7030, 0x60100, 0x100)
    fields = []
    for i in range(5):
        doc, array, header, buffer = [0x90000+i*0x1000+n for n in (0,0x100,0x200,0x300)]
        document = (doc+0x18, 16, 0xa0000+i*8, doc, 0x28)
        add(document[0], struct.pack('<QQ', array, 1), *document[2:])
        arraykey = (array, 8, doc+0x18, array, 8)
        headerkey = (header, 16, array, header, 16)
        body = ('F'+str(i)).encode('utf-16-le')
        bodykey = (buffer, len(body), header, buffer, len(body))
        for key, raw in ((arraykey, struct.pack('<Q', header)),
                         (headerkey, struct.pack('<QQ', buffer, 2)), (bodykey, body)):
            session.q(key[2], key[3]);session.write(key[0],raw);saved[key]=raw
        fields.append(_Field('F'+str(i), document, arraykey, (_Paragraph(headerkey, buffer, 2, body),)))
    modules = ((0x100, b'CODE'),)
    session.write(session.module_base+0x100, b'CODE')
    obj = _Object(0xb0000, 0x180, ((8,4),), (b'OBJ!',))
    session.q(obj.address, session.module_base+obj.vtable_rva)
    session.write(obj.address+8, b'OBJ!')
    text = CurrentTextFence(1, tuple(saved.items()), (), frozenset(), tuple(fields))
    # Fixture deliberately uses the real compiler class/private constructor,
    # not JSON or a substitute type; no claim of actual compiler issuance.
    recipe = _CurrentFocusRecipe(_ISSUER, session=session, context=context, roles=roles, roster=roster,
        segments=segments, objects=(obj,), modules=modules, rewrites=(), text_refresh=text,
        byte_counts={}, observation={'index_zero_based':0}, baseline_packet_id=1)
    return session, context, recipe


def whole_fixture(extra_fixed=0, *, fixed_entries=()):
    s,c,old=fixture()
    known=[];skins=[];wrappers=[]
    def put(key,raw):
        s.q(key[2],key[3]);s.write(key[0],raw)
    for i in range(5):
        skin=_NamedSkin(0xc0000+i*0x1000,0xe0000+i*16)
        ws=(_RequiredWrapper('label',0xd0000+i*0x1000),_RequiredWrapper('description',0xd0400+i*0x1000))
        s.q(skin.owner_slot,skin.display)
        for display,parent in ((skin.display,0x1000),(ws[0].display,skin.display),(ws[1].display,skin.display)):
            s.q(display,s.module_base+VT['container']);s.q(display+0x38,parent)
            s.write(display+0x6a,bytes.fromhex('00400050'))
        array=0x170000+i*0x1000;children=[0x160000+i*0x100,ws[0].display,ws[1].display]
        raw=b''.join(struct.pack('<QQ',d,0xdead0000+j) for j,d in enumerate(children))
        s.write(skin.display+0xd8,struct.pack('<QQ',array,3));s.write(array,raw)
        keys=list(_node_requests(skin.display,skin.owner_slot))
        keys.extend((skin.display+0xd8,16,w.display+0x38,skin.display,0xe8) for w in ws)
        keys.append((array,48,skin.display+0xd8,array,48))
        for j,w in enumerate(ws):keys.extend(_node_requests(w.display,array+(j+1)*16))
        known.append(tuple(keys));skins.append(skin);wrappers.append(ws)
    # Add five description fields so the original text program has ten fields.
    saved=dict(old._text_refresh.baseline_saved);fields=list(old._text_refresh.fields)
    for i in range(5):
        doc,array,header,buffer=(0x110000+i*0x1000+n for n in (0,0x100,0x200,0x300))
        document=(doc+0x18,16,0x120000+i*8,doc,0x28)
        arraykey=(array,8,doc+0x18,array,8);headerkey=(header,16,array,header,16)
        body=('D'+str(i)).encode('utf-16-le');bodykey=(buffer,4,header,buffer,4)
        for key,raw in ((document,struct.pack('<QQ',array,1)),(arraykey,struct.pack('<Q',header)),
                        (headerkey,struct.pack('<QQ',buffer,2)),(bodykey,body)):
            put(key,raw);saved[key]=raw
        fields.append(_Field('D'+str(i),document,arraykey,(_Paragraph(headerkey,buffer,2,body),)))
    for i in range(extra_fixed):
        owner=0x300000+i*0x1000;key=(owner+0x10,1,0x130000+i*8,owner,0x90)
        put(key,b'K');saved[key]=b'K'
    for key, raw in fixed_entries:
        put(key, raw)
        saved[key] = raw
    s.begin(12000,750)
    cold=ModuleWatchReads(s,Limits(max_requests=12000,max_seconds=20));cold.phase='invented_cold'
    for rva,raw in old._modules:cold.module_read(rva,len(raw))
    for key in saved:cold.read(*key)
    for keys in known:
        for key in keys:cold.read(*key)
    for obj in old._objects:cold.object_fields(obj.address,obj.vtable_rva,obj.fields)
    end=s.end()
    text=CurrentTextFence(end['packet_id'],tuple(cold.saved.items()),
        tuple(sorted(set(current_text_exact_ranges(cold)))),frozenset(),tuple(fields))
    result={'kind':'addressless_registered_ui_research','complete':True,'candidate_count':1,
        'product_eligible':False,'build_id':BUILD_ID,'game':s.game.copy(),'session_id':c.session_id,
        'packet_end':end,'module_base':hex(s.module_base),'request_count':cold.count}
    fence=CurrentReadFence(cold,result,text_refresh=text)
    child_recipes=[_compile_owned_children(cold,result=result,fence=fence,context=c,skin=skin,
        wrappers=ws,known_keys=keys) for skin,ws,keys in zip(skins,wrappers,known)]
    delegated={k for keys in known for k in keys};remaining={k:v for k,v in cold.saved.items() if k not in delegated}
    proxy=SimpleNamespace(saved=remaining,objects=cold.objects,modules=cold.modules,session=s)
    heap,objects,modules=CurrentReadFence._compile(proxy,excluded=text.dynamic_keys)
    at={a:r.name for r in old._roles for a in range(r.address,r.address+r.size)}
    segments=[]
    for block in heap:
        off=0
        while off<len(block.expected):
            start=off;role=at.get(block.address+off,'fixed');off+=1
            while off<len(block.expected) and at.get(block.address+off,'fixed')==role:off+=1
            raw=block.expected[start:off]
            segments.append(_Segment((block.address+start,len(raw),block.slot,block.owner,block.span),raw,role))
    base=_CurrentFocusRecipe(_ISSUER,session=s,context=c,roles=old._roles,roster=old._roster,
        segments=old._segments,objects=objects,modules=modules,rewrites=(),text_refresh=text,
        byte_counts={},observation={'as3':hex(old._roster[0]['as3'])},baseline_packet_id=end['packet_id'])
    parts=tuple(_ChildrenPartition(i,r,known[i],()) for i,r in enumerate(child_recipes))
    protected=[]
    for key in remaining:
        protected.extend(((key[0],key[0]+key[1]),(key[2],key[2]+8)))
    for child in child_recipes:
        protected.extend((r.old_request[0],r.old_request[0]+r.old_request[1]) for r in child._roles if r.role in ('skin_fixed','member_fixed'))
    protected.extend((s.module_base+rva,s.module_base+rva+len(raw)) for rva,raw in modules)
    protected.extend((obj.address+off,obj.address+off+size) for obj in objects for off,size in ((0,8),*obj.fields))
    integrated=_IntegratedFocusChildrenRecipe(GROUP_ISSUER,io=cold,fence=fence,context=c,base=base,
        partitions=parts,segments=segments,objects=objects,modules=modules,protected=protected,counts={},source_count=cold.count)
    return s,c,integrated


def move(s,recipe,index=2):
    base=recipe._base_recipe;s.q(0x30100,base._roster[index]['as3']);s.write(0x40100,struct.pack('<i',index))
    for i,row in enumerate(base._roster):s.write(row['as3']+0x100,bytes([int(i==index)]))
    for p in recipe._children:
        skin=p.recipe._skin;ws=p.recipe._wrappers;array=0x180000+p.index*0x1000
        children=[ws[1].display,0x160000+p.index*0x100,0x160800+p.index*0x100,ws[0].display]
        s.write(skin.display+0xd8,struct.pack('<QQ',array,len(children)))
        s.write(array,b''.join(struct.pack('<QQ',d,0xcafe0000+j) for j,d in enumerate(children)))
