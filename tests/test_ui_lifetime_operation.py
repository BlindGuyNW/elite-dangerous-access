"""Invented byte snapshots, closed own-fixture replay, and opt-in own children.

Nothing here discovers a game, uses NVDA, or opens an external process by PID.
The default unittest suite is pure. --own-fixture explicitly runs only the
pinned synthetic helper target and supervisors created by this test itself.
"""
from __future__ import annotations

import copy
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unittest
from unittest.mock import Mock, patch

from elite_access import ui_events as ui
from native.test_ui_lifetime_profile import LifetimeMemory
from native.ui_scheduler_registry import REGISTRY_RVA
from tests import test_ui_events as legacy_tests

ROOT=Path(__file__).resolve().parents[1]


def invented_rows(profile='button-targets'):
    legacy=legacy_tests.ProofTests();legacy.setUp();rows=copy.deepcopy(legacy.rows);config=copy.deepcopy(legacy.config)
    memory=LifetimeMemory();base=memory.base;site,gate,code=ui.LIFETIME_PROFILES[profile]
    components=memory.run()['components'];dependencies={}
    def add(origin,address,size,slot=0,owner=0,span=0,register='none'):
        value={'origin':origin,'address':hex(address),'bytes':size,'owner_slot':hex(slot),'owner':hex(owner),
               'span':span,'register_source':register,'hex':memory.get(address,size).hex()}
        dependencies[(origin,address,size,slot,owner,span,register)]=value
        if origin=='anchored_heap':add('pointer_slot',slot,8)
    for kind,args in memory.calls:
        if kind=='module':add('module',base+args[0],args[1])
        else:add('anchored_heap',*args)
    add('module',base+gate,len(bytes.fromhex(code)))
    e,h,m,u,c,g=memory.resource,memory.holder,memory.movie,memory.manager,memory.component,memory.manager+0x5b0
    registers={'rax':hex(h),'rcx':hex(e),'rdx':hex(h),'rbx':hex(g+0x28),'rsi':hex(g),'rdi':hex(e),'r15':hex(g+0x28)}
    if profile=='button-targets':
        add('anchored_heap',g,0x60,c+0x150,u,0x798)
        add('anchored_heap',memory.node,24,g+0x28,memory.node,24)
    def field(offset,size):
        if profile=='button-targets':add('anchored_heap',e+offset,size,memory.node+16,e,0x818)
        else:add('hit_register',e+offset,size,0,e,0x818,'rcx' if profile=='resource-destructor' else 'rdi')
    field(0,8);field(0x100,8);resources=[]
    if profile!='resource-destructor':
        field(0xe0,8);field(0x478,5);field(0x3a8,8)
        add('anchored_heap',h,8,e+0x3a8,h,0x20);add('anchored_heap',h+0x18,8,e+0x3a8,h,0x20)
        add('anchored_heap',m,8,h+0x18,m,8)
        if profile=='button-targets':
            field(0x108,8);add('anchored_heap',memory.metadata+0x14,8,e+0x108,memory.metadata,0x1c)
        resources=[{'resource':hex(e),'node':hex(memory.node if profile=='button-targets' else 0),
            'mask':'0x8','holder':hex(h),'movie':hex(m),'metadata':hex(memory.metadata if profile=='button-targets' else 0),
            'priority':-15 if profile=='button-targets' else 0,'order_value':1.25 if profile=='button-targets' else 0,
            'gate478':1,'gate47c':0,'target_mask_set':True,'passes_resource_dispatch_gate':True}]
    config.update(ui_profile=profile,fixture_address_translation=False,target_sha256=ui.GAME_SHA256,
                  helper_sha256=ui.LIFETIME_HELPER_SHA256,max_ms=2000,max_hits=8)
    ident=rows[0]['payload'];ident.update(ui_profile=profile,fixture_address_translation=False,sha256=ui.GAME_SHA256,
        base=hex(base),target=hex(base+site),code_hex=code,max_ms=2000,max_hits=8)
    rows.insert(1,legacy.row('ui_probe_ready',identity_code_owner_preflight_verified=False,
        identity_code_runner_preflight_verified=True,thread_context_modified=False,ui_owner_validation='deferred_to_exact_owned_hit'))
    hit_index=next(i for i,row in enumerate(rows) if row['kind']=='ui_probe_hit')
    rows.insert(hit_index,legacy.row('ui_probe_armed',initial_breakpoint_verified=True,threads=1))
    hit=next(row['payload'] for row in rows if row['kind']=='ui_probe_hit')
    hit.update(ui_profile=profile,fixture_address_translation=False,event_source='hardware_execute_breakpoint',
        profile_site_rva=hex(site),decoder_module_base=hex(base),rip=hex(base+site),registers=registers,
        thread_id=8,thread_creation_filetime='200',hit=1,sample=1,
        owner_validation_scope='current_exact_ui_descriptor_dispatch_and_typed_backlinks',
        caller_invalidate_tracked_bindings_required=False,registry_membership_verified=True,all_group_pairs_read=True,
        dependency_recheck_complete=True,timing_includes_debugger_pause=True,raw_dependencies=list(dependencies.values()),
        read_count=len(dependencies)*2,read_bytes=sum(d['bytes'] for d in dependencies.values())*2,
        product_eligible=False,lifetime_proven=False,atomic_frame=False,generation_verified=False,aba_excluded=False,
        global_uniqueness_verified=False,active_input_owner_verified=False,input_delivery_verified=False,
        modal_order_verified=False,initialization_complete=False,component=hex(c),manager=hex(u),
        resource=hex(e if profile!='button-targets' else 0),holder=hex(h if profile.startswith('resource-movie') else 0),
        movie=hex(m if profile.startswith('resource-movie') else 0),group=hex(g if profile=='button-targets' else 0),
        retire_existing_binding=profile!='button-targets',settled=profile=='button-targets',target_count=1 if profile=='button-targets' else 0,
        resources=resources,registered_components=[{'component':x['component'],'manager':x['manager'],'handle':x['handle_address'],
            'handle_slot':x['handle_owner_slot'],'manager_slot':x['manager_owner_slot'],'group_id':x['group_id'],
            'vector_index':x['vector_index'],'raw_handle':x['handle']['raw']} for x in components])
    rows[-1]['payload'].update(ui_profile=profile,fixture_address_translation=False,continuous_coverage_verified=False,
        caller_continuity_gap_on_completion=True,invalidated_samples=0,caller_invalidate_tracked_bindings_required=False,
        atomic_frame=False,lifetime_proven=False,reason='timeout')
    return rows,config


class LifetimeRequestTests(unittest.TestCase):
    def test_only_fixed_profile_names_select_addressless_arguments(self):
        for profile in ui.LIFETIME_PROFILES:
            args=ui.request_arguments({'owner_kind':profile,'questions':['Does the current registered resource change?']})
            self.assertEqual(args,['--ui-owner-kind',profile,'--max-ms','2000','--max-hits','8'])

    def test_every_seed_and_host_override_is_rejected_before_side_effects(self):
        for profile in ui.LIFETIME_PROFILES:
            for name in ('owner','resource','holder','movie','pid','creation','helper','helper_sha256','rva','code','fixture','fixture_address_translation'):
                request={'owner_kind':profile,'questions':['Question'],name:'0x10000'}
                with self.subTest(profile=profile,name=name),self.assertRaises(ValueError):ui.request_arguments(request)
        for change in ({'max_ms':49},{'max_ms':True},{'max_hits':9},{'questions':['']},{'owner_kind':[]}):
            with self.subTest(change=change),self.assertRaises(ValueError):
                ui.request_arguments({'owner_kind':'button-targets','questions':['Question'],**change})

    def test_helper_selection_preserves_legacy_pin_without_starting_a_process(self):
        self.assertEqual(ui.HELPER_SHA256,'38ef287258861bcc0319bfb187c52d9b5d2468c55cb1b57bf84598040ed7011d')
        for name in ('resync-dialog',*ui.LIFETIME_PROFILES):
            request={'owner_kind':name,'questions':['Question']}
            if name=='resync-dialog':request.update(owner='0x10000',resource='0x11000',holder='0x12000',movie='0x13000')
            target=Mock(can_terminate=True,identity={'pid':1,'creation':2,'path':r'C:\invented.exe'})
            target.status.return_value='running';target.matches.return_value=True;target.probe.return_value={'status':'running'}
            with tempfile.TemporaryDirectory() as directory,patch.object(ui,'LIVE_GAME_ENABLED',True),patch.object(ui,'PinnedHelper',side_effect=RuntimeError('fixture_pin_stop')) as pinned,patch.object(ui,'spawn_with_handles') as spawn:
                project=Path(directory);op=ui.UiEventOperation(project,project/'session',target)
                result=op.run(request,threading.Event())
                relative=ui.HELPER_RELATIVE if name=='resync-dialog' else ui.LIFETIME_HELPER_RELATIVE
                digest=ui.HELPER_SHA256 if name=='resync-dialog' else ui.LIFETIME_HELPER_SHA256
                pinned.assert_called_once_with(project/relative,digest);spawn.assert_not_called()
                self.assertEqual(op.config['ui_profile'],name);self.assertFalse(op.config['fixture_address_translation'])
                self.assertEqual(result['outcome'],'not_started');self.assertFalse(result['continuous_coverage_verified'])

    def test_live_debugger_disabled_before_helper_or_process_access(self):
        self.assertFalse(ui.LIVE_GAME_ENABLED)
        with tempfile.TemporaryDirectory() as directory,patch.object(ui,'PinnedHelper') as pin,patch.object(ui,'spawn_with_handles') as spawn:
            for profile in ('resync-dialog',*ui.LIFETIME_PROFILES):
                with self.subTest(profile=profile),self.assertRaisesRegex(RuntimeError,'live_ui_event_disabled'):
                    ui.UiEventOperation(Path(directory),Path(directory)/'session',Mock()).run(
                        {'owner_kind':profile,'questions':['Question']},threading.Event())
            pin.assert_not_called();spawn.assert_not_called()

    def test_larger_output_is_selected_only_for_a_recorded_fixed_profile(self):
        row={'padding':'x'*(ui.MAX_LOG_BYTES+100)}
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'native.jsonl';path.write_text(json.dumps(row)+'\n')
            for metadata in ({},{'ui_profile':'resync-dialog'},{'ui_profile':[]}):
                with self.assertRaisesRegex(ValueError,'output_exceeded'):ui.read_operation_records(path,metadata)
            self.assertEqual(ui.read_operation_records(path,{'ui_profile':'button-targets'}),[row])
            with patch.object(Path,'stat',return_value=Mock(st_size=0)),patch.object(Path,'read_bytes',return_value=b'x'*(ui.MAX_LOG_BYTES+1)):
                with self.assertRaisesRegex(ValueError,'output_exceeded'):ui.read_records(path)


class LifetimeProofTests(unittest.TestCase):
    def test_hits_outside_armed_interval_never_inherit_successful_restoration(self):
        for profile in ui.LIFETIME_PROFILES:
            baseline,config=invented_rows(profile)
            hit=next(r for r in baseline if r['kind']=='ui_probe_hit')
            others=[r for r in baseline if r['kind']!='ui_probe_hit']
            for index in range(len(others)):
                rows=copy.deepcopy(others);rows.insert(index,copy.deepcopy(hit))
                kinds=[r['kind'] for r in rows]
                expected=kinds.index('ui_probe_armed')<index<kinds.index('ui_probe_thread_frozen')
                verdict=ui.verify_result(rows,config,0)
                with self.subTest(profile=profile,index=index):
                    self.assertTrue(verdict['restoration_verified'])
                    self.assertEqual(verdict['observation_success'],expected)

    def test_missing_duplicate_late_arm_and_saved_after_hit_are_not_observations(self):
        for change in ('missing_arm','duplicate_arm','late_arm','saved_after_hit','bad_arm'):
            rows,config=invented_rows();arm=next(r for r in rows if r['kind']=='ui_probe_armed')
            if change=='missing_arm':rows.remove(arm)
            elif change=='duplicate_arm':rows.insert(4,copy.deepcopy(arm))
            elif change=='late_arm':rows.remove(arm);rows.insert(-1,arm)
            elif change=='bad_arm':arm['payload']['initial_breakpoint_verified']=False
            else:
                saved=next(r for r in rows if r['kind']=='ui_probe_thread_saved');rows.remove(saved)
                rows.insert(next(i for i,r in enumerate(rows) if r['kind']=='ui_probe_hit')+1,saved)
            verdict=ui.verify_result(rows,config,0)
            with self.subTest(change=change):
                self.assertTrue(verdict['restoration_verified']);self.assertFalse(verdict['observation_success'])

    def test_success_requires_consistent_reason_exit_code_and_invalidation(self):
        for reason in ('lifetime_observation_invalidated','cancelled','owner_ended','target_exited',
                       'start_timeout','hit_limit','unknown_failure'):
            rows,config=invented_rows();rows[-1]['payload']['reason']=reason
            verdict=ui.verify_result(rows,config,0)
            with self.subTest(reason=reason):
                self.assertTrue(verdict['restoration_verified']);self.assertFalse(verdict['observation_success'])
                self.assertEqual(verdict['observation_status'],'unverified')
        rows,config=invented_rows();verdict=ui.verify_result(rows,config,2)
        self.assertTrue(verdict['restoration_verified']);self.assertFalse(verdict['observation_success'])
        self.assertEqual(verdict['observation_status'],'unverified')
        rows[-1]['payload'].update(reason='cancelled',observation_success=False)
        self.assertEqual(ui.verify_result(rows,config,0)['observation_status'],'observed_then_stopped')

    def test_all_four_profiles_require_recorded_registry_and_typed_relationships(self):
        for name in ui.LIFETIME_PROFILES:
            rows,config=invented_rows(name);verdict=ui.verify_result(rows,config,0)
            with self.subTest(profile=name):
                self.assertTrue(verdict['restoration_verified']);self.assertTrue(verdict['observation_success'])
                self.assertEqual(verdict['observation_status'],'observed')
                self.assertFalse(verdict['product_eligible']);self.assertFalse(verdict['continuous_coverage_verified'])
                self.assertTrue(verdict['caller_continuity_gap_on_completion'])

    def test_wrong_profile_source_translation_ready_or_gate_never_becomes_an_observation(self):
        changes=[('ui_probe_hit',{'ui_profile':'resource-destructor'}),('ui_probe_hit',{'fixture_address_translation':True}),
            ('ui_probe_identity',{'fixture_address_translation':True}),('ui_probe_finished',{'fixture_address_translation':True}),
            ('ui_probe_hit',{'event_source':'visual'}),('ui_probe_hit',{'active_input_owner_verified':True}),
            ('ui_probe_hit',{'raw_dependencies':[]}),('ui_probe_hit',{'resources':[]}),
            ('ui_probe_hit',{'owner_validation_scope':'callback_returned_true'}),
            ('ui_probe_hit',{'read_count':True}),('ui_probe_hit',{'profile_site_rva':'0x761915'}),
            ('ui_probe_hit',{'thread_creation_filetime':'201'}),('ui_probe_hit',{'hit':True}),
            ('ui_probe_identity',{'code_hex':'90'}),('ui_probe_identity',{'max_hits':7}),
            ('ui_probe_ready',{'identity_code_owner_preflight_verified':True}),
            ('ui_probe_ready',{'ui_owner_validation':'already_valid'}),
            ('ui_probe_finished',{'continuous_coverage_verified':True}),('ui_probe_finished',{'caller_continuity_gap_on_completion':False})]
        for kind,change in changes:
            rows,config=invented_rows();next(r['payload'] for r in rows if r['kind']==kind).update(change)
            with self.subTest(kind=kind,change=change):
                verdict=ui.verify_result(rows,config,0);self.assertTrue(verdict['restoration_verified']);self.assertFalse(verdict['observation_success'])

    def test_independent_raw_replay_rejects_byte_mutations_and_fake_heap_anchor(self):
        baseline,config=invented_rows();hit=next(r['payload'] for r in baseline if r['kind']=='ui_probe_hit')
        for index in range(len(hit['raw_dependencies'])):
            rows=copy.deepcopy(baseline);d=next(r['payload'] for r in rows if r['kind']=='ui_probe_hit')['raw_dependencies'][index]
            raw=bytearray.fromhex(d['hex'])
            if int(d['address'],16)==0x180000000+REGISTRY_RVA+0x60:
                raw[3]|=0x10  # A writer lock, not another supported reader count.
            elif d['bytes']==120:
                raw[:4]=struct.pack('<i',7)  # Duplicate signed group, not -2 -> -1.
            else:raw[0]^=1
            d['hex']=raw.hex()
            with self.subTest(index=index):self.assertFalse(ui.verify_result(rows,config,0)['observation_success'])
        for origin in ('visual','anchored_heap','hit_register'):
            rows=copy.deepcopy(baseline);d=next(r['payload'] for r in rows if r['kind']=='ui_probe_hit')['raw_dependencies'][0];d['origin']=origin
            self.assertFalse(ui.verify_result(rows,config,0)['observation_success'])

    def test_supported_reader_count_is_raw_diagnostic_not_a_lock_owned_by_us(self):
        rows,config=invented_rows();hit=next(r['payload'] for r in rows if r['kind']=='ui_probe_hit')
        row=next(d for d in hit['raw_dependencies'] if int(d['address'],16)==0x180000000+REGISTRY_RVA+0x60)
        row['hex']='0100000000000000'
        verdict=ui.verify_result(rows,config,0)
        self.assertTrue(verdict['observation_success']);self.assertFalse(verdict['continuous_coverage_verified'])

    def test_resource_bytes_require_the_actual_register_or_list_owner_request(self):
        for profile in ui.LIFETIME_PROFILES:
            rows,config=invented_rows(profile);hit=next(r['payload'] for r in rows if r['kind']=='ui_probe_hit')
            resource=int(hit['resources'][0]['resource'],16) if hit['resources'] else int(hit['resource'],16)
            # Same bytes and address, but discard the observed owner/register.
            # A generic pointer-slot sample is not a typed resource observation.
            source=next(d for d in hit['raw_dependencies'] if int(d['address'],16)==resource and d['bytes']==8)
            source.update(origin='pointer_slot',owner='0x0',owner_slot='0x0',span=0,register_source='none')
            verdict=ui.verify_result(rows,config,0)
            with self.subTest(profile=profile):
                self.assertTrue(verdict['restoration_verified']);self.assertFalse(verdict['observation_success'])

    def test_unrelated_top_level_binding_cannot_override_recorded_resource_rows(self):
        for profile in ui.LIFETIME_PROFILES:
            rows,config=invented_rows(profile);hit=next(r['payload'] for r in rows if r['kind']=='ui_probe_hit')
            if profile=='button-targets':hit['resource']='0x222000'
            else:hit['group']='0x222000'
            self.assertFalse(ui.verify_result(rows,config,0)['observation_success'])

    def test_bool_cannot_replace_integer_component_index_or_raw_metadata(self):
        for target in ('index','priority','target_count'):
            rows,config=invented_rows();hit=next(r['payload'] for r in rows if r['kind']=='ui_probe_hit')
            if target=='index':hit['registered_components'][0]['vector_index']=False
            elif target=='priority':hit['resources'][0]['priority']=True
            else:hit['target_count']=True
            self.assertFalse(ui.verify_result(rows,config,0)['observation_success'])

    def test_no_hit_and_invalidation_preserve_cleanup_without_inventing_success(self):
        rows,config=invented_rows();rows=[r for r in rows if r['kind']!='ui_probe_hit']
        final=rows[-1]['payload'];final.update(hits=0,observation_success=False,reason='timeout')
        verdict=ui.verify_result(rows,config,0);self.assertTrue(verdict['restoration_verified'])
        self.assertFalse(verdict['observation_success']);self.assertEqual(verdict['observation_status'],'no_hit')
        final['observation_success']=True
        self.assertEqual(ui.verify_result(rows,config,0)['observation_status'],'unverified')
        final.update(observation_success=False,reason='lifetime_observation_invalidated',invalidated_samples=1,caller_invalidate_tracked_bindings_required=True)
        invalid={'schema':1,'source':'native','kind':'ui_lifetime_invalidated','payload':{
            'mode':'owned_game','session_id':config['session_id'],'nonce':config['nonce'],'ui_profile':'button-targets',
            'fixture_address_translation':False,'event_source':'hardware_execute_breakpoint','candidate':None,
            'caller_invalidate_tracked_bindings_required':True,'reason':'registry_unregistered',
            'product_eligible':False,'atomic_frame':False,'lifetime_proven':False,'raw_dependencies':[]}}
        rows.insert(next(i for i,r in enumerate(rows) if r['kind']=='ui_probe_armed')+1,invalid)
        verdict=ui.verify_result(rows,config,2)
        self.assertTrue(verdict['restoration_verified']);self.assertEqual(verdict['observation_status'],'invalidated')
        self.assertTrue(verdict['continuity_invalidated']);self.assertFalse(verdict['observation_success'])
        invalid['payload']['candidate']={'resource':'0x1234'}
        self.assertEqual(ui.verify_result(rows,config,2)['observation_status'],'unverified')

    def test_lifecycle_raw_cannot_be_downgraded_to_the_legacy_verifier(self):
        rows,config=invented_rows();config.pop('ui_profile')
        self.assertFalse(ui.verify_result(rows,config,0)['observation_success'])
        for key,value in (('helper_sha256',ui.HELPER_SHA256),('target_sha256','a'*64)):
            rows,config=invented_rows();config[key]=value
            self.assertFalse(ui.verify_result(rows,config,0)['observation_success'])

    def test_shape_errors_and_missing_ready_are_rejected_without_an_exception(self):
        rows,config=invented_rows()
        for value in (None,[],1,'text'):
            self.assertFalse(ui.verify_result(value,config,0)['observation_success'])
            self.assertFalse(ui.verify_result(rows,value,0)['observation_success'])
        rows=[r for r in rows if r['kind']!='ui_probe_ready']
        self.assertFalse(ui.verify_result(rows,config,0)['observation_success'])

    def test_closed_self_created_native_records_replay_without_a_process(self):
        path=ROOT/'native/build-ui-lifetime/integration-final.json'
        if not path.is_file():self.skipTest('closed local own-fixture evidence is absent')
        report=json.loads(path.read_text());self.assertEqual(report['sha256'],ui.LIFETIME_HELPER_SHA256)
        for item in report['tests']:
            rows=item.get('rows') or []
            ident=next((r['payload'] for r in rows if r.get('kind')=='ui_probe_identity'),None)
            if ident and ident.get('ui_profile') in ui.LIFETIME_PROFILES:
                if ident.get('code_hex') != ui.LIFETIME_PROFILES[ident['ui_profile']][2]:
                    self.skipTest('closed local own-fixture evidence targets a previous build')
                break
        checked=0
        for item in report['tests']:
            rows=item.get('rows')
            if not rows or rows[-1]['kind']=='ui_probe_rejected':continue
            identity=next(r['payload'] for r in rows if r['kind']=='ui_probe_identity');final=rows[-1]['payload']
            config={'mode':'fixture','source':'fixture','session_id':final['session_id'],'nonce':final['nonce'],
                'target':{'pid':identity['pid'],'creation':int(identity['creation_filetime']),'path':identity['path'].removeprefix('\\\\?\\')},
                'target_sha256':identity['sha256'],'helper_sha256':report['sha256'],'ui_profile':identity['ui_profile'],
                'fixture_address_translation':True,'fixture_target_rva':hex(int(identity['target'],16)-int(identity['base'],16)),
                'max_ms':identity['max_ms'],'max_hits':identity['max_hits']}
            verdict=ui.verify_result(rows,config,2 if final['invalidated_samples'] else 0)
            self.assertEqual(verdict['observation_success'],final['observation_success'],item['name'])
            self.assertTrue(verdict['restoration_verified'] or verdict['no_attach_verified'],item['name']);checked+=1
        self.assertEqual(checked,28)


class OwnLifetimeFixture:
    """Only this test's pinned target; no named events precede the operation."""
    def __init__(self, profile):
        from elite_access.process_control import OwnedProcessHandle, same_identity
        self.binary=ROOT/ui.LIFETIME_HELPER_RELATIVE
        assert ui.digest(self.binary)==ui.LIFETIME_HELPER_SHA256
        self.child=subprocess.Popen([str(self.binary),'--fixture-lifetime','--profile',profile],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            text=True,encoding='utf-8',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.cap=OwnedProcessHandle.from_child(self.child,termination=True,read_memory=True)
        self.queue=queue.Queue();self.reader=threading.Thread(target=self._read,daemon=True);self.reader.start()
        self.ready=self.receive()['payload']
        assert self.ready['ui_profile']==profile and self.ready['fixture_address_translation'] is True
        assert same_identity(self.cap.identity,{'pid':self.ready['pid'],
            'creation':int(self.ready['creation_filetime']),'path':self.ready['path'].removeprefix('\\\\?\\')})
        assert self.cap.matches() and self.cap.status()=='running'
        self.spec={'path':str(self.binary),'hash':ui.LIFETIME_HELPER_SHA256,'nonce':self.ready['nonce'],
            'ui_profile':profile,'target_rva':self.ready['target_rva'],
            'arguments':['--lifetime-profile',profile,'--max-ms','2000','--max-hits','2']}

    def _read(self):
        try:
            for line in self.child.stdout:self.queue.put(json.loads(line))
        except BaseException as error:self.queue.put(error)
        finally:self.queue.put(None)

    def receive(self):
        row=self.queue.get(timeout=5)
        if isinstance(row,BaseException):raise row
        assert row is not None,'own_fixture_ended_before_response'
        return row

    def send(self,command):
        self.child.stdin.write(command+'\n');self.child.stdin.flush()
        return self.receive()['payload']

    def close(self):
        from native.test_ui_event_integration import end_child
        try:
            if self.cap.status()=='running':
                try:
                    self.child.stdin.write('quit\n');self.child.stdin.flush();self.child.wait(timeout=6)
                except (OSError,subprocess.TimeoutExpired):
                    # Only a fixture cleanup fallback; never operation success.
                    end_child(self.cap)
                    raise AssertionError('own_fixture_required_emergency_cleanup')
            self.child.wait(timeout=3)
        finally:
            self.cap.close();self.reader.join(timeout=2)
            for stream in (self.child.stdin,self.child.stdout,self.child.stderr):stream.close()


def own_case(name,profile,session):
    from native import test_ui_event_integration as prior
    fixture=OwnLifetimeFixture(profile);stop=threading.Event()
    op=ui.UiEventOperation(ROOT,session,fixture.cap);before=fixture.send('snapshot')
    spec=copy.deepcopy(fixture.spec);ready=armed=None;hold=None
    try:
        if name=='normal':armed=lambda _:fixture.send('run')
        elif name=='no_hit':spec['arguments'][spec['arguments'].index('--max-ms')+1]='150'
        elif name=='invalidated':
            fixture.send('unregister');armed=lambda _:fixture.send('run')
        elif name=='stop_before_go':ready=lambda _:stop.set()
        elif name=='stop_after_armed':armed=lambda _:stop.set()
        elif name=='drain_timeout':
            spec['arguments']+=['--fixture-cleanup-fault','drain-timeout']
            hold=prior.RecoveryHoldObservation(fixture,op);armed=lambda _:stop.set()
        else:raise AssertionError(name)
        began=time.monotonic()
        report=prior.run_bounded(op,{},stop,_fixture=spec,_on_ready=ready,_on_armed=armed)
        elapsed=time.monotonic()-began;prior.assert_operation_ended(op)
        config={k:v for k,v in op.config.items() if k!='handles'}
        raw_path=Path(config['raw_path']);raw=raw_path.read_bytes()
        records=ui.read_operation_records(raw_path,config)
        evidence={'config':config,'records':records,'raw_sha256':hashlib.sha256(raw).hexdigest(),
            'raw_bytes':len(raw),'guardian_result':prior.read_optional(Path(config['job'])/'guardian-result.json'),
            'helper_returncode':op.helper_child.poll(),'guardian_returncode':op.guardian_child.poll()}
        target=fixture.cap.probe();after=None;hold_result=None;containment=None
        assert report['completion_verified'] is True and report['supervision_finished'] is True,report
        assert report['recovery_handles_retained'] is False and report['product_eligible'] is False,report
        assert report['continuous_coverage_verified'] is False and report['ui_profile']==profile,report
        if name=='drain_timeout':
            assert report['outcome']=='contained_by_target_termination',report
            hold_result=hold.finish()
            containment=prior.assert_drain_containment(report,evidence,fixture.cap.identity,config['helper'])
            assert target['status']=='exited' and target['signaled'] is True,target
        else:
            assert target['status']=='running' and fixture.cap.matches(),target
            after=fixture.send('snapshot');prior.same_register_state(before,after)
            assert after['own_site_exceptions']==0 and after['zero_dr_own_site_exceptions']==0,after
            if name=='stop_before_go':
                assert report['no_attach_verified'] is True and report['outcome']=='not_attached',report
                prior.assert_not_attached(evidence)
            else:
                assert report['outcome']=='restored_target_alive' and report['restoration_verified'] is True,report
                expected='observed' if name=='normal' else 'invalidated' if name=='invalidated' else 'no_hit'
                assert report['observation_status']==expected,report
                assert report['observation_success'] is (name=='normal'),report
                assert report['caller_continuity_gap_on_completion'] is True,report
                assert report['caller_invalidate_tracked_bindings_required'] is True,report
                if name=='normal':assert report['hits']==2,report
        recovery=prior.verify_saved_recovery(session,fixture.cap.identity,config['job'])
        return {'name':name,'profile':profile,'passed':True,'elapsed_seconds':elapsed,
            'report':report,'before':before,'after':after,'target':target,'evidence':evidence,
            'recovery':recovery,'recovery_hold':hold_result,'containment':containment}
    except BaseException as error:
        error.fixture_evidence={'name':name,'profile':profile,'config':op.config,'report':op.report,
            'raw':Path(op.config['raw_path']).read_text() if op.config and Path(op.config['raw_path']).exists() else None}
        raise
    finally:
        try:
            if hold:hold.close()
        finally:fixture.close()


def run_own_fixture(output):
    if os.name!='nt':raise RuntimeError('own fixture requires Windows x64')
    sources=['src/elite_access/ui_events.py','src/elite_access/process_control.py',
        'tests/test_ui_lifetime_operation.py','tests/test_ui_events.py',
        'native/ui_scheduler_discovery.py','native/ui_scheduler_registry.py',
        'native/ui_lifetime_profile.h','native/ui_event_probe.cpp',
        ui.LIFETIME_HELPER_RELATIVE,ui.HELPER_RELATIVE,'research.py']
    def hashes():return {name:ui.digest(ROOT/name) for name in sources}
    before=hashes();cases=[('normal',p) for p in ui.LIFETIME_PROFILES]
    cases += [(name,'button-targets') for name in ('no_hit','invalidated','stop_before_go','stop_after_armed','drain_timeout')]
    report={'scope':'only self-created synthetic target and helper/guardian children; no game/NVDA/input',
        'source_before':before,'tests':[],'game_lifecycle_observed':False,'product_eligible':False}
    began=time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix='elite_lifetime_operation_') as directory:
            for index,(name,profile) in enumerate(cases):
                session=Path(directory)/('fixture_'+str(index));session.mkdir()
                report['tests'].append(own_case(name,profile,session))
                print(name,profile,'PASS',flush=True)
            # Existing public default still selects and runs the previous pin.
            from native import test_ui_event_integration as prior
            session=Path(directory)/'legacy';session.mkdir()
            report['tests'].append(prior.local_case('normal_eight_hits',session,ui.HELPER_SHA256))
            print('legacy resync fixture PASS',flush=True)
        report['passed']=True
    except BaseException as error:
        report.update(passed=False,error=str(error),traceback=traceback.format_exc(),
            failure_evidence=getattr(error,'fixture_evidence',None))
    finally:
        report['elapsed_seconds']=time.monotonic()-began;report['source_after']=hashes()
        report['sources_unchanged']=report['source_before']==report['source_after']
        report['passed']=report.get('passed',False) and report['sources_unchanged']
        output=Path(output);output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps({'passed':report['passed'],'tests':len(report['tests']),
        'elapsed_seconds':report['elapsed_seconds'],'sources_unchanged':report['sources_unchanged'],'error':report.get('error')}))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    if '--own-fixture' in sys.argv:
        parser=argparse.ArgumentParser();parser.add_argument('--own-fixture',action='store_true')
        parser.add_argument('--output',required=True);arguments=parser.parse_args()
        raise SystemExit(run_own_fixture(arguments.output))
    unittest.main(verbosity=2)
