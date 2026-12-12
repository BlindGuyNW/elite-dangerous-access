"""Invented private unit compositions; no live/cold-compiler issuance claim.

The source graphs are issued by the repository's existing fixture constructors
and pass the production private guards. No production source is rewritten.
"""
import struct,json
from native.fixtures.current_focus_children_test_fixture import whole_fixture
from native.fixtures.current_focus_runtime_test_fixture import fixture as source_runtime_fixture,new_string
from native.fixtures.current_focus_literal_test_fixture import fixture as source_literal_fixture
from native.current_focus_projection_cold import _ProjectionColdDescriptor,_RowProjectionTarget,_ISSUER as COLD_ISSUER,canonical
from native.current_focus_projection_fresh import _SelectedProjectionProgram,_ISSUER
from native.current_runtime_projection import _RuntimeSelectedProjectionProgram,_ISSUER as RUNTIME_ISSUER
from native.current_literal_projection import _LiteralSelectedProjectionProgram,_ISSUER as LITERAL_ISSUER
from native.current_menu_content import PreparedCurrentMenu,_digest,_LIMITATIONS,VISIBLE_SCOPE
from elite_access.observation_context import CurrentContent,ContextIdentity,ReviewedSource,ObservationContext

def program_for(c,r):
    # These are deliberately manufactured typed compiler objects for control-flow
    # tests. The separate closed replay test exercises the real cold compiler.
    rows=[];owner={'resource':123};root={'display':456}
    role=next(x for x in r._base_recipe._roles if x.name=='current_focus')
    for i,item in enumerate(r._base_recipe._roster):
        control={'as3':item['as3'],'traits':item['traits'],'display':item['display'],'owner_slot':item['slot']}
        envelope={'scope':'supported_help','current':{'control':control,'focus_display_path':[item['display'],456]},
            'context_texts':[],'displayed_value':None,'expanded':None,'numeric_range':[],'position_scope':VISIBLE_SCOPE}
        rows.append(_RowProjectionTarget(i,'F'+str(i),'D'+str(i),item['as3'],item['traits'],item['display'],item['slot'],
            role.address,(item['display'],456),canonical(envelope),'{}'))
    control=json.loads(rows[0]._binding_json)['current']['control']
    old=PreparedCurrentMenu(CurrentContent('menu:'+'a'*64,'control:'+_digest({'owner':owner,'root':root,'control':control}),
        role='button',label='F0',focused=True,position=1,count=5,position_scope=VISIBLE_SCOPE),
        'a'*64,_digest(json.loads(rows[0]._binding_json)),'supported_help',limitations=_LIMITATIONS+('position_and_count_current_visible_only',))
    d=_ProjectionColdDescriptor(COLD_ISSUER,recipe=r,context=c,rows=rows,scope={'manager':{'as3':100},
        'rule':'bubble_until_handled_or_matching_ceiling_or_null_parent','condition':'conditional_only'},
        prepared=old,context_fingerprint='a'*64,source_proofs=())
    p=_SelectedProjectionProgram(_ISSUER,d,c,owner,root)
    return p

def projection_fixture():
    s,c,r=whole_fixture()
    return s,c,r,program_for(c,r)

def runtime_fixture():
    s,c,cap,peer=source_runtime_fixture();s.now=0.0
    program=_RuntimeSelectedProjectionProgram(RUNTIME_ISSUER,program_for(c,cap._original),cap)
    return s,c,cap,peer,program

def literal_fixture():
    s,c,cap,peer=source_literal_fixture();s.now=0.0
    runtime_program=_RuntimeSelectedProjectionProgram(RUNTIME_ISSUER,program_for(c,cap._original),cap._runtime)
    return s,c,cap,peer,_LiteralSelectedProjectionProgram(LITERAL_ISSUER,runtime_program,cap)

def change_opaque(peer,literal,value=24):
    for role in literal._roles:peer.put(role.node+24,struct.pack('<I',value))

def observe(test,verifier):
    channel=object()
    owner=ObservationContext(ContextIdentity('a'*64,'synthetic','unit'),ReviewedSource('synthetic','b'*64,'c'*64,'unit'),
        channel=channel,verify_fence=verifier,ttl_ns=1_500_000_000,max_fence_span_ns=1_500_000_000,
        clock_ns=lambda:int(test.s.now*1_000_000_000))
    result=owner.validate(owner.begin_observation(channel=channel),channel=channel)
    return result,owner
