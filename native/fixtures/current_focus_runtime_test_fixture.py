"""Invented capability constructor; never historical or live issuance proof."""
import struct,json
from native.current_focus_recipe import _Segment
from native.current_focus_children_recipe import _IntegratedFocusChildrenRecipe,_ISSUER
from native.current_focus_children_recipe import _check_protected
from native.current_read_fence import CurrentReadFence
from native.current_text_fence import CurrentTextFence,current_text_exact_ranges
from native.current_focus_runtime_dependencies import _RuntimeDependencies,_ISSUER as RUNTIME_ISSUER,LOCK_RVA
from native.fixtures.current_focus_children_wire_test_fixture import fixture as wire_fixture

def fixture(extra_fixed=0):
    s,c,r,peer=wire_fixture(extra_fixed=extra_fixed)
    s.module_size=104906752
    receiver,slot,node,chars=0x240000,0x238000,0x250000,0x260000
    field=(receiver+0x88,8,slot,receiver|2,4094)
    field2=(field[0],8,slot+0x100,receiver|2,4094)
    nk=(node,40,field[0],node,40);ck=(chars,7,node,chars,7)
    header=struct.pack('<QQQIIII',chars,0x270000,0,5,0x123456,7,0)
    added=((field,struct.pack('<Q',node)),(field2,struct.pack('<Q',node)),(nk,header),(ck,b'pointer'))
    for key,raw in added:
        peer.q(key[2],key[3]);peer.put(key[0],raw);r._io.saved[key]=raw
    r._io.modules[(LOCK_RVA,8)]=bytes(8);peer.put(s.module_base+LOCK_RVA,bytes(8))
    r._io.count+=5;s.command_id+=5;peer.command_id+=5
    oldtext=r._base_recipe._text_refresh
    text=CurrentTextFence(oldtext.baseline_packet_id,tuple(r._io.saved.items()),
        current_text_exact_ranges(r._io),oldtext.baseline_exact_read_keys,oldtext.fields)
    r._base_recipe._text_refresh=text
    fence=r._fence
    fence.text_refresh=text
    heap,objects,modules=CurrentReadFence._compile(r._io,excluded=r._base_recipe._text_refresh.dynamic_keys)
    fence._requests=(tuple(('module',(rv,len(raw)),raw,len(raw)) for rv,raw in modules)
        +tuple(('read',h.request,h.expected,len(h.expected)) for h in heap)
        +tuple(('object',(o.address,o.vtable_rva,o.fields),dict(zip(o.fields,o.expected)),sum(map(len,o.expected))) for o in objects))
    original=_IntegratedFocusChildrenRecipe(_ISSUER,io=r._io,fence=fence,context=c,base=r._base_recipe,
        partitions=r._children,segments=r._segments+tuple(_Segment(k,v,'fixed') for k,v in added),
        objects=r._objects,modules=r._modules+((LOCK_RVA,bytes(8)),),
        protected=r._protected+tuple((k[0],k[0]+k[1]) for k,v in added),counts=r._counts,source_count=r._io.count)
    original._protected=_check_protected(original._io,original._base_recipe,original._children)[1]
    cap=_RuntimeDependencies(RUNTIME_ISSUER,original,c,field,nk,ck,header,b'pointer',added,
        json.dumps({'scope':'INVENTED private unit fixture; not compiler/live issuance'}))
    cap._require_owner(s,c)
    return s,c,cap,peer

def new_string(peer,cap,*,node=0x280000,chars=0x290000,text=b'button'):
    peer.q(cap._field[0],node)
    header=struct.pack('<QQQIIII',chars,0x270000,0,6,0x654321,len(text),0)
    peer.put(node,header);peer.put(chars,text)
    return node,chars
