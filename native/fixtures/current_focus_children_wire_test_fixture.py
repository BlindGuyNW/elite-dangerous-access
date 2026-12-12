"""Invented memory behind the REAL frozen ModuleWatchSession decoder/pipeline.

No process is opened. Cold capability rebinding below is a fixture constructor,
never a historical live proof or a public loader.
"""
from copy import copy
from datetime import datetime,timezone
from io import StringIO
from queue import Queue
from threading import RLock
from types import SimpleNamespace
import json,struct,time
from native.module_watch import ModuleWatchReads,ModuleWatchSession
from native.current_focus_recipe import _CurrentFocusRecipe,_ISSUER as FOCUS_ISSUER
from native.current_children_recipe import _ChildrenRecipe,_ISSUER as CHILD_ISSUER
from native.current_focus_children_recipe import _IntegratedFocusChildrenRecipe,_ChildrenPartition,_ISSUER
from native.fixtures.current_focus_children_test_fixture import whole_fixture

class Peer:
    def __init__(self,session,memory,clock=None,wait=0):
        self.session=session;self.memory=memory;self.command_id=session.command_id
        self.packet=None;self.commands=[];self.writes=[];self.ends=0;self.anchors={}
        self.before=None;self.partial=False;self.flush_fail=False;self.wrong_response=False
        self.clock=clock;self.wait=wait
    def raw(self,address,size):return bytes(self.memory[address+i] for i in range(size))
    def put(self,address,raw):self.memory.update({address+i:b for i,b in enumerate(raw)})
    def q(self,address,value):self.put(address,struct.pack('<Q',value))
    def identity(self):return {'pid':self.session.game['pid'],'creation_filetime':str(self.session.game['creation']),
        'build_id':self.session.build_id}
    def write(self,text):
        lines=text.splitlines();self.writes.append(tuple(lines))
        if self.wait:time.sleep(self.wait)
        if self.clock:self.clock.value+=.00026+len(lines)*.00011
        for pos,line in enumerate(lines):
            if self.partial and len(lines)>1 and pos==1:raise OSError('partial-write')
            self.command_id+=1;word,*rawargs=line.split();args=tuple(rawargs)
            self.commands.append((word,args))
            if self.before:self.before(word,args)
            payload={'command_id':self.command_id,**self.identity()}
            if word=='begin':
                self.packet=self.command_id;self.count=0;self.anchors={}
                payload.update(packet_id=self.packet,max_commands=int(args[0]),max_elapsed_ms=int(args[1]),
                    pending=True,validated=False,mapping_validation='packet_observed_pages_ranges_end_pending_v3')
                kind='native_packet_started'
            elif word in ('read','module','object'):
                self.count+=1
                payload.update(packet_id=self.packet,pending=True,validated=False,
                    mapping_validation='packet_observed_pages_ranges_end_pending_v3',product_eligible=False,
                    atomic_snapshot=False,aba_excluded=False,object_lifetime='unproven',runtime_semantics=None)
                if word=='read':
                    a,n,slot,owner,span=map(int,args)
                    if self.raw(slot,8)!=struct.pack('<Q',owner):raise ValueError('peer-owner-mismatch')
                    if self.anchors.setdefault(slot,owner)!=owner:raise ValueError('peer-anchor-conflict')
                    assert owner<=a<a+n<=owner+span
                    payload.update(address=hex(a),size=n,owner_address=hex(slot),expected_owner=hex(owner),
                        bytes_hex=self.raw(a,n).hex(),double_read_equal=True,owner_anchor_checked=True)
                    kind='native_pending_sample'
                elif word=='module':
                    rva,n=map(int,args)
                    payload.update(module_base=hex(self.session.module_base),module_size=self.session.module_size,
                        rva=hex(rva),address=hex(self.session.module_base+rva),size=n,
                        bytes_hex=self.raw(self.session.module_base+rva,n).hex(),double_read_equal=True,
                        owner_anchor_checked=False,main_image_mapping_verified=True)
                    kind='native_pending_module_sample'
                else:
                    a,vt=map(int,args[:2]);fields=[tuple(map(int,v.split(':'))) for v in args[2:]]
                    assert self.raw(a,8)==struct.pack('<Q',self.session.module_base+vt)
                    payload.update(object_address=hex(a),vtable_rva=hex(vt),vtable_checked_per_field=True,
                        owner_proven=False,fields=[{'offset':hex(off),'size':n,'stable':True,'error':None,
                            'first_hex':self.raw(a+off,n).hex(),'second_hex':self.raw(a+off,n).hex()} for off,n in fields])
                    kind='native_pending_object_snapshot'
            elif word=='end':
                self.ends+=1
                assert int(args[0])==self.packet
                valid=all(self.raw(slot,8)==struct.pack('<Q',owner) for slot,owner in self.anchors.items())
                payload.update(packet_id=self.packet,commands=self.count,first_command_id=self.packet+1,
                    last_command_id=self.command_id-1,pending=False,validated=valid,
                    mapping_validation='packet_observed_pages_initial_ranges_and_end_v3',
                    anchor_validation='per_request_and_end',identity_and_file_verified_at_end=True,
                    product_eligible=False,atomic_snapshot=False,aba_excluded=False)
                kind='native_packet_finished';self.packet=None
            else:raise AssertionError(word)
            if self.wrong_response and len(lines)>1:payload['command_id']+=1
            record={'schema':1,'source':'native','kind':kind,
                'observed_at':datetime.now(timezone.utc).isoformat(),'payload':payload}
            self.session.messages.put(json.dumps(record)+'\n')
        return len(text)
    def flush(self):
        if self.flush_fail and self.writes and len(self.writes[-1])>1:raise OSError('flush-failure')

def fixture(extra_fixed=0,clock=None,wait=0,guarded=False):
    old,c,r=whole_fixture(extra_fixed=extra_fixed)
    s=object.__new__(ModuleWatchSession)
    for name in ('game','build_id','module_base','module_size','command_id','pending_commands'):
        setattr(s,name,getattr(old,name))
    s.packet_id=None;s.closed=False;s.connection_failed=False;s._pipelined=None;s.lock=RLock()
    s._buffered_raw_chars=None
    s.messages=Queue();s.timeout=.01;s.log=StringIO();s.observer=None
    peer=Peer(s,old.memory,clock=clock,wait=wait)
    s.child=SimpleNamespace(stdin=peer,poll=lambda:None)
    s.write=peer.put;s.q=peer.q
    if guarded:
        from native.registered_ui_acquisition import _GuardedSession
        control=SimpleNamespace(stopped=False)
        def check():
            if control.stopped:raise ValueError('fixture-control-stopped')
        control.check=check
        peer.control=control;s=_GuardedSession(s,control)
    cold=ModuleWatchReads(s,r._io.limits)
    cold.saved=dict(r._io.saved);cold.modules=dict(r._io.modules);cold.objects=dict(r._io.objects)
    cold.count=r._io.count;cold.phase=r._io.phase;cold.module_packet_id=r._io.module_packet_id
    fence=copy(r._fence);fence.session=s
    base=r._base_recipe
    b=_CurrentFocusRecipe(FOCUS_ISSUER,session=s,context=c,roles=base._roles,roster=base._roster,
        segments=base._segments,objects=base._objects,modules=base._modules,rewrites=base._rewrites,
        text_refresh=base._text_refresh,byte_counts=base._byte_counts,observation=base._observation,
        baseline_packet_id=base._baseline_packet_id)
    parts=[]
    for p in r._children:
        child=p.recipe
        new=_ChildrenRecipe(CHILD_ISSUER,session=s,context=c,skin=child._skin,wrappers=child._wrappers,
            roles=child._roles,fixed=child._fixed,packet=child._baseline_packet,fence=fence)
        parts.append(_ChildrenPartition(p.index,new,p.keys,p.provenance))
    integrated=_IntegratedFocusChildrenRecipe(_ISSUER,io=cold,fence=fence,context=c,base=b,partitions=parts,
        segments=r._segments,objects=r._objects,modules=r._modules,protected=r._protected,
        counts=r._counts,source_count=cold.count)
    return s,c,integrated,peer
