"""Owned synthetic target + observer only; never discovers or attaches a game.

The target is this new helper's --fixture-lifetime mode. Its actual register
boundary is invented assembly; the fixture-only decoder arena/RIP translation
is explicit in every result and is not evidence of a game lifecycle hit.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes as W
import hashlib
import json
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

from native.test_ui_event_probe import Fixture, K, NO_WINDOW, select, verify_cleanup
from native.test_ui_event_owned_probe import Handshake, creation, inherit, never_attached

PROFILES = ('resource-movie-bound','resource-movie-release','button-targets','resource-destructor')
GAME_HASH = 'ed5a8f8cd10f9a80d3bda5badd7ba1d4fcfc15996c8c7e018852cb170e264b63'
K.TerminateProcess.argtypes, K.TerminateProcess.restype = [W.HANDLE,W.UINT], W.BOOL
K.CheckRemoteDebuggerPresent.argtypes, K.CheckRemoteDebuggerPresent.restype = [W.HANDLE,ctypes.POINTER(W.BOOL)], W.BOOL


class LifetimeFixture(Fixture):
    def __init__(self,binary,profile):
        self.binary,self.profile=binary,profile
        self.process=subprocess.Popen([str(binary),'--fixture-lifetime','--profile',profile],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,creationflags=NO_WINDOW)
        self.lines=queue.Queue();self.reader=threading.Thread(target=self._read,daemon=True);self.reader.start()
        self.ready=self.next()['payload'];self.events=[];self.children=[]
        assert self.ready['ui_profile']==profile and self.ready['fixture_address_translation'] is True
        prefix='Local\\EliteUiProbe_'+self.ready['nonce'][:32]
        for suffix in ('cancel','armed'):
            handle=K.CreateEventW(None,True,False,prefix+'_'+suffix)
            assert handle;self.events.append(handle)
        self.cancel,self.armed=self.events

    def arguments(self,**overrides):
        args={'--pid':str(self.process.pid),'--expected-creation':self.ready['creation_filetime'],
            '--expected-path':str(self.binary),'--expected-sha256':hashlib.sha256(self.binary.read_bytes()).hexdigest(),
            '--nonce':self.ready['nonce'],'--lifetime-profile':self.profile}
        args.update(overrides)
        return [str(self.binary),'--probe-fixture']+[str(v) for row in args.items() for v in row]

    def close(self):
        self.cancel_probe()
        for child in reversed(self.children):
            try:child.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                # Never kill an attached observer first. These original Popen
                # handles own only this script's target and observer children.
                accepted=bool(K.TerminateProcess(int(self.process._handle),75))
                assert accepted or K.WaitForSingleObject(int(self.process._handle),0)==0
                child.kill();child.communicate(timeout=3);self.process.wait(timeout=3)
        super().close()


class LifetimeHandshake(Handshake):
    def __init__(self,binary,profile):
        self.f=LifetimeFixture(binary,profile)
        self.runner=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)'],creationflags=NO_WINDOW)
        self.runner_creation=creation(self.runner)
        self.handles=[inherit(self.f.process,0x100410),inherit(self.runner,0x101000)]
        self.prefix='Local\\EliteUiProbe_'+self.f.ready['nonce'][:32]
        self.go,self.ready=[K.CreateEventW(None,True,False,self.prefix+'_'+s) for s in ('go','ready')]
        assert self.go and self.ready;self.f.events.extend((self.go,self.ready))


def proof(rows,before,after,fixture):
    final=verify_cleanup(rows,before,after)
    assert final['cleanup_debug_events_drained'] and final['cleanup_queue_quiescent'] and final['suspend_balance_verified']
    assert final['restoration_verified'] and not final['recovery_required']
    assert final['fixture_address_translation'] is True and final['ui_profile']==fixture.profile
    assert not after['own_site_exceptions'] and not after['zero_dr_own_site_exceptions']
    assert final['hits']==len(select(rows,'ui_probe_hit'))
    assert not final['continuous_coverage_verified'] and final['caller_continuity_gap_on_completion']
    for row in rows:
        p=row['payload'];assert row['source']=='fixture' and p['mode']=='fixture'
        assert p['session_id']=='owned-fixture-handshake' and p['nonce']==fixture.ready['nonce']
    ident=lambda p:(p['thread_id'],p['creation_filetime'])
    saved={ident(p):p for p in select(rows,'ui_probe_thread_saved')}
    restored={ident(p) for p in select(rows,'ui_probe_thread_restored')}
    exited={ident(p) for p in select(rows,'ui_probe_thread_exited') if p['saved']}
    assert set(saved)==restored|exited
    frozen={(ident(p),p['phase']):p for p in select(rows,'ui_probe_thread_frozen')}
    resumed={(ident(p),p['phase']):p for p in select(rows,'ui_probe_thread_resumed')}
    gone={(ident(p),p['private_suspend_phase']) for p in select(rows,'ui_probe_thread_exited') if p['private_suspend_held']}
    assert set(frozen)==set(resumed)|gone
    for key,p in resumed.items():
        assert p['verified'] and p['prior_count']==frozen[key]['suspend_count_before']+1
    return final


def run(binary,output):
    started=time.monotonic()
    report={'schema':1,'scope':'same_image_synthetic_fixture_only','game_connected':False,
        'game_rva_hit_verified':False,'fixture_address_translation':True,'complete':False,
        'binary':str(binary),'sha256':hashlib.sha256(binary.read_bytes()).hexdigest(),'tests':[]}
    def save():
        report['elapsed_seconds']=time.monotonic()-started
        output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    def record(name,**details):report['tests'].append({'name':name,'passed':True,**details});save()
    output.parent.mkdir(parents=True,exist_ok=True);save()
    try:
        for profile in PROFILES:
            with LifetimeHandshake(binary,profile) as h:
                before=h.f.send('snapshot');p=h.start(**{'--max-hits':'2'})
                h.wait_ready(p);assert K.SetEvent(h.go);h.f.wait_armed(p);h.f.send('run')
                rows=h.f.finish(p);after=h.f.send('snapshot');final=proof(rows,before,after,h.f)
                ready=select(rows,'ui_probe_ready')[-1]
                assert not ready['identity_code_owner_preflight_verified'] and ready['identity_code_runner_preflight_verified']
                assert ready['ui_owner_validation']=='deferred_to_exact_owned_hit'
                hits=select(rows,'ui_probe_hit');assert len(hits)==2 and final['observation_success']
                for hit in hits:
                    assert hit['ui_profile']==profile and hit['fixture_address_translation'] is True
                    assert hit['owner_validated'] and hit['registry_membership_verified'] and hit['all_group_pairs_read']
                    assert hit['dependency_recheck_complete'] and hit['raw_dependencies']
                    assert not hit['caller_invalidate_tracked_bindings_required']
                    assert hit['component']==h.f.ready['component'] and hit['manager']==h.f.ready['manager']
                    assert not hit['product_eligible'] and not hit['lifetime_proven'] and not hit['generation_verified']
                    assert not hit['active_input_owner_verified'] and not hit['atomic_frame'] and not hit['aba_excluded']
                    if profile!='button-targets':assert hit['resource']==h.f.ready['resource'] and hit['retire_existing_binding']
                    if profile.startswith('resource-movie'):assert hit['holder']==h.f.ready['holder'] and hit['movie']==h.f.ready['movie']
                record('two_hardware_hits_'+profile,rows=rows,before=before,after=after)

        for profile,command,expect_success in (
            ('resource-movie-release','empty-buttons',True),('resource-destructor','empty-buttons',True),
            ('resource-destructor','stale-holder',True),('button-targets','empty-buttons',True),
            ('button-targets','dirty',True),
            *((p,'unregister',False) for p in PROFILES),
            ('resource-movie-bound','wrong-register',False),('button-targets','wrong-manager',False)):
            with LifetimeHandshake(binary,profile) as h:
                h.f.send(command);before=h.f.send('snapshot');p=h.start(**{'--max-hits':'1'})
                h.wait_ready(p);assert K.SetEvent(h.go);h.f.wait_armed(p);h.f.send('run')
                rows=h.f.finish(p,0 if expect_success else 2);after=h.f.send('snapshot');final=proof(rows,before,after,h.f)
                assert final['observation_success'] is expect_success
                if not expect_success:
                    rejected=select(rows,'ui_lifetime_invalidated');assert len(rejected)==1 and not select(rows,'ui_probe_hit')
                    assert rejected[0]['candidate'] is None and rejected[0]['caller_invalidate_tracked_bindings_required']
                    assert final['invalidated_samples']==1 and final['caller_invalidate_tracked_bindings_required']
                elif profile=='button-targets':
                    hit=select(rows,'ui_probe_hit')[0]
                    if command=='empty-buttons':assert hit['resources']==[] and hit['target_count']==0
                    if command=='dirty':assert hit['settled'] is False
                record(profile+'_'+command,rows=rows,before=before,after=after)

        for condition in ('before_go_cancel','before_go_timeout','armed_cancel','quiet_timeout','owner_death','new_thread'):
            with LifetimeHandshake(binary,'button-targets') as h:
                before=h.f.send('snapshot')
                overrides={'--max-ms':'150'} if condition=='quiet_timeout' else {'--max-hits':'2'}
                if condition=='before_go_timeout':overrides['--start-timeout-ms']='100'
                p=h.start(**overrides);h.wait_ready(p)
                if condition=='before_go_cancel':h.f.cancel_probe()
                elif condition!='before_go_timeout':
                    assert K.SetEvent(h.go);h.f.wait_armed(p)
                    if condition=='armed_cancel':h.f.cancel_probe()
                    elif condition=='owner_death':h.end_runner()
                    elif condition=='new_thread':h.f.send('run-new')
                rows=h.f.finish(p);after=h.f.send('snapshot')
                if condition.startswith('before_go'):
                    final=never_attached(rows,h.f);assert before['threads']==after['threads']
                else:final=proof(rows,before,after,h.f)
                if condition!='new_thread':assert not final['observation_success']
                record(condition,rows=rows,before=before,after=after)

        for command in ('exception','foreign-break','foreign-single'):
            with LifetimeHandshake(binary,'resource-movie-bound') as h:
                before=h.f.send('snapshot');p=h.start(**{'--max-hits':'1'})
                h.wait_ready(p);assert K.SetEvent(h.go);h.f.wait_armed(p);h.f.send(command)
                rows=h.f.finish(p);after=h.f.send('snapshot');proof(rows,before,after,h.f)
                assert after['handled_exceptions']==1 and select(rows,'ui_probe_exception_forwarded')
                record('foreign_exception_'+command,rows=rows,before=before,after=after)

        for index in range(4):
            with LifetimeHandshake(binary,PROFILES[index]) as h:
                h.f.send('prepare-burst');before=h.f.send('snapshot')
                p=h.start(**{'--fixture-cancel-at-own-hit':'1'})
                h.wait_ready(p);assert K.SetEvent(h.go);h.f.wait_armed(p);h.f.send('run-burst')
                rows=h.f.finish(p);time.sleep(.05);after=h.f.send('snapshot');final=proof(rows,before,after,h.f)
                assert final['reason']=='cancelled' and not final['observation_success']
                record('sixteen_threads_pending_cancel_'+PROFILES[index],rows=rows,before=before,after=after)

        for fault in ('drain-timeout','drain-event','final-restore'):
            with LifetimeHandshake(binary,'button-targets') as h:
                h.f.send('prepare-burst');recovery=K.CreateEventW(None,True,False,h.prefix+'_recovery');assert recovery;h.f.events.append(recovery)
                p=h.start(**{'--fixture-cancel-at-own-hit':'1','--fixture-cleanup-fault':fault})
                h.wait_ready(p);assert K.SetEvent(h.go);h.f.wait_armed(p)
                h.f.process.stdin.write('run-burst\n');h.f.process.stdin.flush()
                assert K.WaitForSingleObject(recovery,3000)==0
                present=W.BOOL();assert K.CheckRemoteDebuggerPresent(int(h.f.process._handle),ctypes.byref(present)) and present.value
                assert K.TerminateProcess(int(h.f.process._handle),71)
                pending=K.WaitForSingleObject(int(h.f.process._handle),30)
                p.kill();stdout,stderr=p.communicate(timeout=3);h.f.process.wait(timeout=3)
                assert not stdout and not stderr and h.f.process.returncode==71 and p.returncode!=0
                assert K.WaitForSingleObject(int(h.f.process._handle),0)==0
                record('requires_held_target_containment_'+fault,target_termination_accepted=True,
                    target_signaled_before_helper_cleanup=pending==0,target_signaled_after_helper_cleanup=True,
                    target_exit_code=71,helper_exit_code=p.returncode,debugger_present_during_hold=True,
                    recovery_hold_observed=True,completed_success_output=False)

        for forbidden in ('--expected-resource','--expected-holder','--expected-movie','--ui-owner','--target-rva','--expected-code','--lifetime-profile','--fixture-cleanup-fault'):
            with LifetimeHandshake(binary,'button-targets') as h:
                values={'--session-id':'owned-fixture-handshake','--target-handle':str(h.handles[0]),'--owner-handle':str(h.handles[1]),
                    '--owner-pid':str(h.runner.pid),'--owner-creation':h.runner_creation,'--owner-path':sys.executable,
                    '--start-event':h.prefix+'_go','--ui-owner-kind':'button-targets','--expected-sha256':GAME_HASH}
                args=h.f.arguments(**values);i=args.index('--lifetime-profile');del args[i:i+2]
                args[1]='--probe-owned-game';args.extend([forbidden,'1'])
                startup=subprocess.STARTUPINFO();startup.lpAttributeList={'handle_list':h.handles}
                child=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                    close_fds=True,startupinfo=startup,creationflags=NO_WINDOW);h.f.children.append(child)
                rows=h.f.finish(child,2);last=select(rows,'ui_probe_rejected')[-1]
                assert last['reason']=='unknown_option' and last['attach_attempted'] is False
                assert last['thread_preflight_attempted'] is False and last['dr_modification_attempted'] is False
                record('game_parser_rejects_before_process_access_'+forbidden,rows=rows)
        report['complete']=True;save()
    except BaseException as error:
        report['failure']={'type':type(error).__name__,'message':str(error)};save();raise
    return report


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--probe',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():raise ValueError('output_exists')
    result=run(args.probe.resolve(strict=True),args.output)
    print(json.dumps({k:v for k,v in result.items() if k!='tests'}))


if __name__=='__main__':main()
