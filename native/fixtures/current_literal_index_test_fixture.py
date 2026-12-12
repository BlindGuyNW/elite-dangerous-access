"""Invented owned catalog; both literal compilers issue their own capability.

The original/runtime graphs use the existing native unit fixture constructors.
No compiler expected data or production guard is replaced.
"""
import struct
from native.as3_catalog import decode_slot_rows
from native.fixtures.current_focus_runtime_test_fixture import fixture as runtime_fixture
from native.current_focus_recipe import _Segment
from native.current_text_fence import CurrentTextFence,current_text_exact_ranges
from native.current_read_fence import CurrentReadFence
from native.current_focus_children_recipe import _IntegratedFocusChildrenRecipe,_ISSUER as CHILD_ISSUER,_check_protected
from native.current_focus_runtime_dependencies import _RuntimeDependencies,_ISSUER as RUNTIME_ISSUER

def fixture(*,alias=False,extra=(),protected_extra=(),value_owner=False):
    session,context,runtime,peer=runtime_fixture()
    original=runtime._original;io=original._io
    instance,traits,rows,slot=0x40000000,0x41000000,0x42000000,0x45000000
    nodes=(0x43000000,0x43000100);chars=(0x44000000,0x44000100)
    names=(b'symbol',b'other');catalog=traits+0x28
    items=[(nodes[0],names[0]),(nodes[1],names[1])]
    if alias:items.append(items[0])
    raw_rows=[];decoded=[]
    for i,(node,word) in enumerate(items):
        raw=bytearray(64)
        struct.pack_into('<QqIIQ',raw,0,node,-1,(9 if value_owner and i==0 else 3)<<6|4,0x88+i*8,0)
        raw_rows.append(bytes(raw))
        row,=decode_slot_rows(bytes(raw),i)
        row.update(relative_index=i,name=word.decode(),name_node=hex(node),namespace_pointer='0x0',row_address=hex(rows+i*64))
        decoded.append(row)
    added=[((instance+0x28,8,slot,instance,4096),struct.pack('<Q',traits)),
           ((traits,8,instance+0x28,traits,0xe8),struct.pack('<Q',session.module_base+0x04dfc0b0)),
           ((catalog,32,instance+0x28,traits,0x48),struct.pack('<4Q',0,0,rows,len(items))),
           ((rows,64*len(items),catalog+16,rows,64*len(items)),b''.join(raw_rows))]
    for i,(node,word) in enumerate(items):
        pos=nodes.index(node);address=chars[pos]
        header=struct.pack('<QQQIIII',address,0,0,20,0x123456,len(word),0)
        added.append(((node,40,rows+i*64,node,40),header))
        if pos==i:added.append(((address,len(word),node,address,len(word)),word))
    if value_owner:
        added.extend((((instance+0x88,8,slot,instance,4096),struct.pack('<Q',nodes[0])),
            ((nodes[0],40,instance+0x88,nodes[0],40),struct.pack('<QQQIIII',chars[0],0,0,20,0x123456,len(names[0]),0))))
    added.extend(extra)
    for key,raw in added:
        peer.q(key[2],key[3]);peer.put(key[0],raw);io.saved[key]=raw
    io.count+=len(added);session.command_id+=len(added);peer.command_id+=len(added)
    old=original._base_recipe._text_refresh
    text=CurrentTextFence(old.baseline_packet_id,tuple(io.saved.items()),current_text_exact_ranges(io),old.baseline_exact_read_keys,old.fields)
    original._base_recipe._text_refresh=text;original._fence.text_refresh=text
    heap,objects,modules=CurrentReadFence._compile(io,excluded=text.dynamic_keys)
    original._fence._requests=(tuple(('module',(rva,len(raw)),raw,len(raw))for rva,raw in modules)
        +tuple(('read',h.request,h.expected,len(h.expected))for h in heap)
        +tuple(('object',(o.address,o.vtable_rva,o.fields),dict(zip(o.fields,o.expected)),sum(map(len,o.expected)))for o in objects))
    protected=_check_protected(io,original._base_recipe,original._children)[1]+tuple(protected_extra)
    original=_IntegratedFocusChildrenRecipe(CHILD_ISSUER,io=io,fence=original._fence,context=context,
        base=original._base_recipe,partitions=original._children,
        segments=original._segments+tuple(_Segment(k,v,'fixed')for k,v in added),
        objects=original._objects,modules=original._modules,protected=protected,
        counts=original._counts,source_count=io.count)
    runtime=_RuntimeDependencies(RUNTIME_ISSUER,original,context,runtime._field,runtime._node,runtime._chars,
        runtime._old_node_raw,runtime._old_chars_raw,runtime._source_keys,runtime._proof_json)
    report={'complete':True,'build_id':session.build_id,'request_count':io.count,
        'game':dict(session.game),'packet_end':{'packet_id':original._fence.baseline_packet_id},
        'candidates':[{'details':{'catalog':{'kind':'as3_slot_catalog','instance':hex(instance),'traits':hex(traits),
            'containers':[{'address':hex(catalog),'slot_array':hex(rows),'own_count':len(items),'base_index':0,
                'parent_container':'0x0','retained_count':len(items),'slots':decoded}]}}}]}
    runtime._require_owner(session,context)
    return session,context,runtime,report,peer
