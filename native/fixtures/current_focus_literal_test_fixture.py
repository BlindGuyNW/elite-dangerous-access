"""Invented owned graph and private unit capability; not compiler issuance."""
import json,struct
from native.current_focus_recipe import _Segment
from native.current_read_fence import CurrentReadFence
from native.current_text_fence import CurrentTextFence,current_text_exact_ranges
from native.current_focus_children_recipe import _check_protected
from native.current_focus_literal_metadata import _Literal,_LiteralMetadata,_Definition,_ISSUER,_role_snapshot
from native.fixtures.current_focus_runtime_test_fixture import fixture as runtime_fixture

def fixture(extra_fixed=0):
    s,c,runtime,p=runtime_fixture(extra_fixed)
    original=runtime._original;io=original._io
    node,chars,slot1,slot2=0x30000000,0x31000000,0x32000000,0x32000008
    header=struct.pack('<QQQIIII',chars,0x270000,0,20,0x123456,6,0)
    keys=((node,40,slot1,node,40),(node,40,slot2,node,40));ck=(chars,6,node,chars,6)
    added=tuple((key,header) for key in keys)+((ck,b'symbol'),)
    for key,raw in added:p.q(key[2],key[3]);p.put(key[0],raw);io.saved[key]=raw
    io.count+=len(added);s.command_id+=len(added);p.command_id+=len(added)
    original._source_count=io.count
    original._segments+=tuple(_Segment(k,v,'fixed') for k,v in added)
    old=original._base_recipe._text_refresh
    text=CurrentTextFence(old.baseline_packet_id,tuple(io.saved.items()),current_text_exact_ranges(io),old.baseline_exact_read_keys,old.fields)
    original._base_recipe._text_refresh=text;original._fence.text_refresh=text
    heap,objects,modules=CurrentReadFence._compile(io,excluded=text.dynamic_keys)
    original._fence._requests=(tuple(('module',(rv,len(raw)),raw,len(raw)) for rv,raw in modules)
        +tuple(('read',h.request,h.expected,len(h.expected)) for h in heap)
        +tuple(('object',(o.address,o.vtable_rva,o.fields),dict(zip(o.fields,o.expected)),sum(map(len,o.expected))) for o in objects))
    original._protected=_check_protected(io,original._base_recipe,original._children)[1]
    from native.current_focus_children_recipe import _IntegratedFocusChildrenRecipe,_ISSUER as integrated_issuer
    from native.current_focus_runtime_dependencies import _RuntimeDependencies,_ISSUER as runtime_issuer
    original=_IntegratedFocusChildrenRecipe(integrated_issuer,io=io,fence=original._fence,context=c,
        base=original._base_recipe,partitions=original._children,segments=original._segments,
        objects=original._objects,modules=original._modules,protected=original._protected,
        counts=original._counts,source_count=io.count)
    runtime=_RuntimeDependencies(runtime_issuer,original,c,runtime._field,runtime._node,runtime._chars,
        runtime._old_node_raw,runtime._old_chars_raw,runtime._source_keys,runtime._proof_json)
    role=_Literal(node,keys,header,ck,b'symbol',json.dumps([{'scope':'invented unit fixture'}]))
    roles=(role,);unsupported='[]';d=_Definition(_ISSUER,runtime,original,c,roles,unsupported,_role_snapshot(roles))
    cap=_LiteralMetadata(_ISSUER,runtime,original,c,roles,unsupported,d)
    cap._require_owner(s,c)
    return s,c,cap,p
