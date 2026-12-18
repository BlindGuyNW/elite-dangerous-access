"""Bounded UI event research with two independent holders of recovery handles.

This channel never supplies product speech. Only the worker which proved game
launch ownership may create an operation. The guardian receives capabilities,
not PIDs to reopen. A helper cannot attach until both supervisors are ready.
"""
from __future__ import annotations

import ctypes
from contextlib import contextmanager
from ctypes import wintypes as W
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import struct
import sys
import threading
import time
import uuid

from .process_control import OwnedProcessHandle, same_identity

GAME_SHA256 = 'b1e9c86ca6c3d7ea693cc86972562cedd6251702b19d1e1565b37108378ae8ae'
# Replaced only together with the reviewed native build and its verification.
HELPER_SHA256 = '38ef287258861bcc0319bfb187c52d9b5d2468c55cb1b57bf84598040ed7011d'
HELPER_RELATIVE = 'native/build-ui-event-drain/elite-ui-event-probe.exe'
LIFETIME_HELPER_SHA256 = '37a7be2d16a4ca6957110349834acaeb68b1b01f8f6ea561fc2771d855b44ef0'
LIFETIME_HELPER_RELATIVE = 'native/build-ui-lifetime/elite-ui-event-probe.exe'
# Exact reviewed game sites and surrounding file/live code gates. Requests do
# not supply an address, RVA, gate, helper path or hash for these profiles.
LIFETIME_PROFILES = {
    'resource-movie-bound': (0x460143d, 0x4601416, 'e8259316fc4c8bb424a80000004584ff4c8bbc24a00000004c8ba424e0000000488987a8030000744a'),
    'resource-movie-release': (0x4584fa1, 0x4584f88, '48399fa8030000741ce80ab41efc488b97a8030000488b4870e8fa261ffc48899fa8030000'),
    'button-targets': (0x45e896b, 0x45e8951, '488b461848f7d0482187e0000000488b1b493bdf0f8538ffffff488b06488bceff5008'),
    'resource-destructor': (0x4577b10, 0x4577b10, '48895c24185556574883ec20488d0515d31101488bf9488901488d0568d51101488981e8000000'),
}
# This pin includes the resumed-thread exception drain regression (R20).
# Keep an explicit hold switch without changing the fixture-only test path.
# The first fixed-profile live trial ended with an unhandled single-step at
# the observed site despite a completed DR restore and immediate alive probe.
# Keep all debugger profiles unavailable until delivery/exit evidence is fixed.
LIVE_GAME_ENABLED = False
MAX_LOG_BYTES = 2 * 1024 * 1024
MAX_LIFETIME_LOG_BYTES = 32 * 1024 * 1024
CANCEL_GRACE = 1.5
SUPERVISION_LIMIT = 12.0
POLL = .01


def save_json(path, value):
    from .runtime_common import atomic_json
    atomic_json(Path(path), value)


def save_cleanup_report(path, report):
    """A recording fault must not discard live recovery handles."""
    try:
        save_json(path, report)
        return True
    except (OSError, ValueError, TypeError) as error:
        report['report_write_error'] = str(error)
        return False


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def request_arguments(request):
    """Legacy resync seeds or a fixed addressless lifecycle profile only."""
    if not isinstance(request, dict):
        raise ValueError('UI 관측 요청의 필드가 유효하지 않습니다.')
    profile = request.get('owner_kind')
    if not isinstance(profile, str) or profile not in ('resync-dialog', *LIFETIME_PROFILES):
        raise ValueError('검증된 고정 UI 관측 profile만 사용할 수 있습니다.')
    allowed = {'owner_kind', 'max_ms', 'max_hits', 'questions'}
    if profile == 'resync-dialog':
        allowed |= {'owner', 'resource', 'holder', 'movie'}
    if set(request) - allowed:
        raise ValueError('선택한 UI profile에 허용되지 않은 주소 또는 요청 필드입니다.')
    args = ['--ui-owner-kind', profile]
    addresses = (('owner', '--ui-owner'), ('resource', '--expected-resource'),
                 ('holder', '--expected-holder'), ('movie', '--expected-movie'))
    for key, option in (addresses if profile == 'resync-dialog' else ()):
        value = request.get(key)
        if not isinstance(value, str) or not re.fullmatch(r'0x[0-9a-fA-F]{1,16}', value):
            raise ValueError('현재 관측한 객체 주소가 필요합니다.')
        number = int(value, 16)
        if not 0x10000 <= number < 0x800000000000 or number % 8:
            raise ValueError('객체 주소 범위 또는 정렬이 유효하지 않습니다.')
        args += [option, hex(number)]
    for key, option, default, upper in (('max_ms', '--max-ms', 2000, 2000),
                                        ('max_hits', '--max-hits', 8, 8)):
        value = request.get(key, default)
        if type(value) is not int or not (50 if key == 'max_ms' else 1) <= value <= upper:
            raise ValueError('UI 관측 시간과 횟수가 허용 범위를 벗어났습니다.')
        args += [option, str(value)]
    questions = request.get('questions')
    if (not isinstance(questions, list) or not 1 <= len(questions) <= 8
            or any(not isinstance(q, str) or not q.strip() or len(q) > 1000 for q in questions)):
        raise ValueError('UI 관측에는 구체적인 연구 질문이 필요합니다.')
    return args


def read_records(path, *, max_bytes=MAX_LOG_BYTES):
    if type(max_bytes) is not int or max_bytes not in (MAX_LOG_BYTES, MAX_LIFETIME_LOG_BYTES):
        raise ValueError('unsupported_helper_output_limit')
    path = Path(path)
    if path.stat().st_size > max_bytes:
        raise ValueError('bounded_helper_output_exceeded')
    raw = path.read_bytes()
    if len(raw) > max_bytes:
        raise ValueError('bounded_helper_output_exceeded')
    if raw and not raw.endswith(b'\n'):
        raise ValueError('helper_record_incomplete')
    rows = [json.loads(line) for line in raw.decode('utf-8').splitlines()]
    if len(rows) > 4096 or any(not isinstance(row, dict) for row in rows):
        raise ValueError('helper_record_limit_or_shape')
    return rows


def read_operation_records(path, config):
    """Only a recorded, fixed new profile selects the larger bounded format."""
    profile = config.get('ui_profile') if isinstance(config, dict) else None
    limit = MAX_LIFETIME_LOG_BYTES if isinstance(profile, str) and profile in LIFETIME_PROFILES else MAX_LOG_BYTES
    return read_records(path, max_bytes=limit)


def _lifetime_address(value, *, zero=False):
    if not isinstance(value, str) or not re.fullmatch(r'0x[0-9a-f]{1,16}', value):
        raise ValueError('lifetime_address_shape')
    number = int(value, 16)
    if not (0 if zero else 1) <= number < 0x800000000000:
        raise ValueError('lifetime_address_range')
    return number


class _LifetimeEvidence:
    """Reconstruct recorded bytes only. Never reads a process or invents data."""
    def __init__(self, rows, base, registers, profile):
        self.base, self.bytes, self.requests = base, {}, {}
        if not isinstance(rows, list) or not 1 <= len(rows) <= 4096:
            raise ValueError('lifetime_dependency_count')
        for row in rows:
            if not isinstance(row, dict) or set(row) != {
                    'origin','address','bytes','owner_slot','owner','span','register_source','hex'}:
                raise ValueError('lifetime_dependency_shape')
            a = _lifetime_address(row['address']); size = row['bytes']; span = row['span']
            slot, owner = (_lifetime_address(row[k], zero=True) for k in ('owner_slot','owner'))
            origin, register = row['origin'], row['register_source']
            if (type(size) is not int or not 1 <= size <= 4096 or a + size > 0x800000000000
                    or type(span) is not int or not 0 <= span <= 1048576
                    or not isinstance(row['hex'], str) or not re.fullmatch('[0-9a-f]+', row['hex'])
                    or len(row['hex']) != size * 2):
                raise ValueError('lifetime_dependency_bytes')
            if origin == 'module':
                if slot or owner or span or register != 'none' or not base <= a < a+size <= base+0x64dc000:
                    raise ValueError('lifetime_module_source')
            elif origin == 'pointer_slot':
                if slot or owner or span or register != 'none' or size != 8 or a % 8:
                    raise ValueError('lifetime_slot_source')
            elif origin == 'anchored_heap':
                if (not owner or owner % 8 or not slot or slot % 8 or register != 'none'
                        or not owner <= a < a+size <= owner+span
                        or a < base+0x64dc000 and a+size > base):
                    raise ValueError('lifetime_heap_source')
            elif origin == 'hit_register':
                expected = 'rcx' if profile == 'resource-destructor' else 'rdi'
                if (profile == 'button-targets' or slot or span != 0x818 or register != expected
                        or owner != registers[expected] or owner % 8
                        or not owner <= a < a+size <= owner+span
                        or a < base+0x64dc000 and a+size > base):
                    raise ValueError('lifetime_register_source')
            else:
                raise ValueError('lifetime_dependency_origin')
            key = (origin,a,size,slot,owner,span,register)
            if key in self.requests:
                raise ValueError('lifetime_dependency_duplicate')
            raw = bytes.fromhex(row['hex']); self.requests[key] = raw
            for index, byte in enumerate(raw):
                at = a+index
                if at in self.bytes and self.bytes[at] != byte:
                    raise ValueError('lifetime_overlapping_bytes_changed')
                self.bytes[at] = byte
        for origin, address, size, slot, owner, span, register in self.requests:
            if origin == 'anchored_heap' and self.q(slot) != owner:
                raise ValueError('lifetime_owner_anchor_changed')

    def get(self, address, size):
        try:
            return bytes(self.bytes[address+i] for i in range(size))
        except KeyError as error:
            raise ValueError('lifetime_evidence_missing') from error

    def q(self, address):
        return struct.unpack('<Q', self.get(address,8))[0]

    def module(self, rva, size):
        return self.requests[('module',self.base+rva,size,0,0,0,'none')]

    def read(self, address, size, slot, owner, span):
        if self.q(slot) != owner:
            raise ValueError('lifetime_evidence_owner_changed')
        return self.requests[('anchored_heap',address,size,slot,owner,span,'none')]

    def reg(self, owner, offset, size, register):
        return self.requests[('hit_register',owner+offset,size,0,owner,0x818,register)]


def _lifetime_hit_verified(hit, config, identity, originals):
    """Check exact site/source and independently replay typed registry bytes."""
    try:
        from native.ui_scheduler_discovery import read_ui_scheduler_components
        name = config['ui_profile']; site, gate, code = LIFETIME_PROFILES[name]
        fixture = config['mode'] == 'fixture'
        if (hit.get('ui_profile') != name or hit.get('fixture_address_translation') is not fixture
                or hit.get('event_source') != 'hardware_execute_breakpoint'
                or hit.get('owner_validation_scope') != 'current_exact_ui_descriptor_dispatch_and_typed_backlinks'
                or hit.get('caller_invalidate_tracked_bindings_required') is not False
                or any(hit.get(key) is not True for key in ('owner_validated','registry_membership_verified',
                    'all_group_pairs_read','dependency_recheck_complete','timing_includes_debugger_pause'))
                or any(hit.get(key) is not False for key in ('product_eligible','lifetime_proven','atomic_frame',
                    'generation_verified','aba_excluded','global_uniqueness_verified','active_input_owner_verified',
                    'input_delivery_verified','modal_order_verified','initialization_complete'))):
            return False
        base = _lifetime_address(hit['decoder_module_base'])
        if base % 0x10000 or base+0x64dc000 > 0x800000000000:
            return False
        if not fixture and base != _lifetime_address(identity['base']):
            return False
        if _lifetime_address(hit['profile_site_rva']) != site or hit.get('rip') != identity['target']:
            return False
        thread = hit.get('thread_id'), str(hit.get('thread_creation_filetime'))
        if thread not in originals:
            return False
        if (not isinstance(hit.get('registers'), dict) or set(hit['registers']) != {'rax','rcx','rdx','rbx','rsi','rdi','r15'}):
            return False
        regs = {key:_lifetime_address(value,zero=True) for key,value in hit['registers'].items()}
        raw = _LifetimeEvidence(hit.get('raw_dependencies'),base,regs,name)
        if raw.module(gate,len(bytes.fromhex(code))).hex() != code:
            return False
        if (type(hit.get('read_count')) is not int or not len(raw.requests)*2 <= hit['read_count'] <= 4096
                or type(hit.get('read_bytes')) is not int or not sum(len(b) for b in raw.requests.values())*2 <= hit['read_bytes'] <= 1048576):
            return False
        discovery = read_ui_scheduler_components(raw.read,raw.module,build_id=GAME_SHA256,module_base=base)
        components = discovery['components']
        expected = [{'component':c['component'],'manager':c['manager'],'handle':c['handle_address'],
            'handle_slot':c['handle_owner_slot'],'manager_slot':c['manager_owner_slot'],
            'group_id':c['group_id'],'vector_index':c['vector_index'],'raw_handle':c['handle']['raw']} for c in components]
        if hit.get('registered_components') != expected:
            return False
        if any(not isinstance(actual,dict) or set(actual)!=set(wanted)
               or any(type(actual[key]) is not type(value) for key,value in wanted.items())
               for actual,wanted in zip(hit['registered_components'],expected)):
            return False
        c,u = (_lifetime_address(hit[k]) for k in ('component','manager'))
        if not any(int(item['component'],16)==c and int(item['manager'],16)==u for item in components):
            return False

        def resource(address, node=0, *, metadata=False):
            def field(offset,size):
                if name=='button-targets':
                    return raw.read(address+offset,size,node+16,address,0x818)
                return raw.reg(address,offset,size,'rdi')
            if address % 8 or struct.unpack('<Q',field(0,8))[0]!=base+0x5694e38 or struct.unpack('<Q',field(0x100,8))[0]!=u:
                raise ValueError('lifetime_resource_type_owner')
            mask = struct.unpack('<Q',field(0xe0,8))[0]; gates = field(0x478,5)
            h=struct.unpack('<Q',field(0x3a8,8))[0];m=0;t=0;priority=0;order=0
            if h:
                if h % 8 or struct.unpack('<Q',raw.read(h,8,address+0x3a8,h,0x20))[0]!=base+0x51c30f0:
                    raise ValueError('lifetime_holder_type')
                m=struct.unpack('<Q',raw.read(h+0x18,8,address+0x3a8,h,0x20))[0]
                if not m or m % 8 or struct.unpack('<Q',raw.read(m,8,h+0x18,m,8))[0]!=base+0x4e9a810:
                    raise ValueError('lifetime_movie_type')
            if metadata:
                t=struct.unpack('<Q',field(0x108,8))[0]
                value=raw.read(t+0x14,8,address+0x108,t,0x1c)
                priority=struct.unpack_from('<h',value)[0];order=struct.unpack_from('<f',value,4)[0]
                if not math.isfinite(order):
                    raise ValueError('lifetime_metadata_not_finite')
            return {'resource':hex(address),'node':hex(node),'mask':hex(mask),'holder':hex(h),'movie':hex(m),
                'metadata':hex(t),'priority':priority,'order_value':order,'gate478':gates[0],'gate47c':gates[4],
                'target_mask_set':bool(mask&8),'passes_resource_dispatch_gate':gates[0]!=0 and gates[4]==0}

        if name == 'button-targets':
            g=u+0x5b0;sentinel=g+0x28
            raw.read(g,0x60,c+0x150,u,0x798)
            if (regs['rsi']!=g or regs['r15']!=sentinel or regs['rbx']!=sentinel
                    or _lifetime_address(hit['group'])!=g or hit.get('retire_existing_binding') is not False
                    or any(hit.get(key)!='0x0' for key in ('resource','holder','movie'))
                    or tuple(raw.q(g+x) for x in (0,8,16,24,32))!=(base+0x5694788,1,2,4,8)):
                return False
            flags=raw.get(g+0x38,2)
            if any(v>1 for v in flags) or hit.get('settled') is not (flags[0]==0):
                return False
            node=raw.q(sentinel);previous=sentinel;seen=set();addresses=set();resources=[]
            while node!=sentinel:
                raw.read(node,24,previous,node,24)
                if node in seen or len(seen)>=32 or raw.q(node+8)!=previous:
                    return False
                seen.add(node);e=raw.q(node+16)
                if e in addresses:
                    return False
                addresses.add(e);resources.append(resource(e,node,metadata=True));previous=node;node=raw.q(node)
            count=struct.unpack('<I',raw.get(g+0x3c,4))[0]
            if raw.q(g+0x30)!=previous or count!=sum(r['target_mask_set'] for r in resources):
                return False
            if type(hit.get('target_count')) is not int or hit['target_count']!=count:
                return False
        else:
            e=regs['rcx' if name=='resource-destructor' else 'rdi']
            register='rcx' if name=='resource-destructor' else 'rdi'
            if (not e or e % 8 or hit.get('resource')!=hex(e)
                    or struct.unpack('<Q',raw.reg(e,0,8,register))[0]!=base+0x5694e38
                    or struct.unpack('<Q',raw.reg(e,0x100,8,register))[0]!=u
                    or hit.get('retire_existing_binding') is not True
                    or hit.get('group')!='0x0' or hit.get('settled') is not False
                    or type(hit.get('target_count')) is not int or hit['target_count']!=0):
                return False
            resources=[] if name=='resource-destructor' else [resource(e)]
            if resources:
                expected_holder=regs['rax' if name=='resource-movie-bound' else 'rdx']
                if not expected_holder or resources[0]['holder']!=hex(expected_holder):
                    return False
                if hit.get('holder')!=resources[0]['holder'] or hit.get('movie')!=resources[0]['movie']:
                    return False
            elif hit.get('holder')!='0x0' or hit.get('movie')!='0x0':
                return False
        # C++ float JSON uses six significant digits; compare the raw finite
        # value at that exact precision, without treating any bool as a number.
        actual_resources=hit.get('resources')
        if not isinstance(actual_resources,list) or len(actual_resources)!=len(resources):
            return False
        for actual,expected_resource in zip(actual_resources,resources):
            if not isinstance(actual,dict) or set(actual)!=set(expected_resource):
                return False
            for key,value in expected_resource.items():
                if key=='order_value':
                    if type(actual[key]) not in (int,float) or not math.isfinite(actual[key]) or actual[key]!=float(format(value,'.6g')):
                        return False
                elif type(actual[key]) is not type(value) or actual[key]!=value:
                    return False
        return True
    except (KeyError,ValueError,TypeError,OverflowError,ImportError,struct.error):
        return False


def _lifetime_contract(rows, config, identity, originals):
    """The semantic verdict is separate from the unchanged DR/drain proof."""
    name=config['ui_profile'];site,gate,code=LIFETIME_PROFILES[name]
    fixture=config.get('mode')=='fixture';final=rows[-1]['payload']
    invalid=[r['payload'] for r in rows if r.get('kind')=='ui_lifetime_invalidated']
    hits=[r['payload'] for r in rows if r.get('kind')=='ui_probe_hit']
    verdict={'observation_success':False,'observation_status':'unverified',
             'continuity_invalidated':bool(invalid),'caller_invalidate_tracked_bindings_required':True}
    try:
        if (config.get('fixture_address_translation') is not fixture
                or config.get('source')!=('fixture' if fixture else 'native')
                or not fixture and (config.get('helper_sha256')!=LIFETIME_HELPER_SHA256 or config.get('target_sha256')!=GAME_SHA256)):
            return verdict
        if (identity.get('ui_profile')!=name or final.get('ui_profile')!=name
                or identity.get('fixture_address_translation') is not fixture or final.get('fixture_address_translation') is not fixture
                or final.get('continuous_coverage_verified') is not False or final.get('caller_continuity_gap_on_completion') is not True
                or any(final.get(k) is not False for k in ('product_eligible','atomic_frame','lifetime_proven'))):
            return verdict
        base=_lifetime_address(identity['base']);target=_lifetime_address(identity['target'])
        expected_site=_lifetime_address(config['fixture_target_rva']) if fixture else site
        expected_code='90' if fixture else code
        if base % 0x10000 or target!=base+expected_site or identity.get('code_hex')!=expected_code:
            return verdict
        if (type(identity.get('max_ms')) is not int or not 50<=identity['max_ms']<=2000
                or type(identity.get('max_hits')) is not int or not 1<=identity['max_hits']<=8
                or identity['max_ms']!=config.get('max_ms') or identity['max_hits']!=config.get('max_hits')):
            return verdict
        ready=[r['payload'] for r in rows if r.get('kind')=='ui_probe_ready']
        if len(ready)!=1 or any(ready[0].get(k) is not v for k,v in (
                ('identity_code_owner_preflight_verified',False),('identity_code_runner_preflight_verified',True),('thread_context_modified',False))) or ready[0].get('ui_owner_validation')!='deferred_to_exact_owned_hit':
            return verdict
        order=[r['kind'] for r in rows]
        ready_index=order.index('ui_probe_ready');attached_index=order.index('ui_probe_attached')
        if not order.index('ui_probe_identity')<ready_index<attached_index:
            return verdict
        armed=[i for i,kind in enumerate(order) if kind=='ui_probe_armed']
        if len(armed)>1:
            return verdict
        if armed:
            arm=rows[armed[0]]['payload']
            if (armed[0]<=attached_index or arm.get('initial_breakpoint_verified') is not True
                    or type(arm.get('threads')) is not int or arm['threads']<=0):
                return verdict
        # A valid byte snapshot is not evidence that it was captured while the
        # breakpoint was armed. Cleanup can restore registers successfully even
        # when a reordered observation is outside that interval.
        cleanup_kinds={'ui_probe_thread_freeze_deferred','ui_probe_thread_frozen',
            'ui_probe_thread_disarmed','ui_probe_thread_restored','ui_probe_thread_resumed',
            'ui_probe_cleanup','ui_probe_cleanup_error','ui_probe_cleanup_event',
            'ui_probe_initial_breakpoint_cancelled','ui_probe_cleanup_queue_quiescent'}
        observation_end=next((i for i,kind in enumerate(order) if kind in cleanup_kinds
            or kind in ('ui_probe_error','ui_probe_target_exit','ui_lifetime_invalidated')),len(rows)-1)
        saved_at={};exited=set()
        for i,row in enumerate(rows):
            item=row['payload'];kind=row['kind']
            key=(item.get('thread_id'),str(item.get('creation_filetime')))
            if kind=='ui_probe_thread_saved':
                if i<=attached_index:
                    return verdict
                saved_at[key]=i
            elif kind=='ui_probe_thread_exited':
                exited.add(key)
            elif kind=='ui_probe_hit':
                hit_key=(item.get('thread_id'),str(item.get('thread_creation_filetime')))
                if (not armed or not armed[0]<i<observation_end or hit_key in exited
                        or hit_key not in saved_at or saved_at[hit_key]>=i):
                    return verdict
        if (type(final.get('hits')) is not int or final['hits']!=len(hits) or len(hits)>identity['max_hits']
                or type(final.get('invalidated_samples')) is not int or final['invalidated_samples']!=len(invalid)
                or len(invalid)>1 or final.get('caller_invalidate_tracked_bindings_required') is not bool(invalid)):
            return verdict
        for index,hit in enumerate(hits,1):
            if type(hit.get('hit')) is not int or hit['hit']!=index or not _lifetime_hit_verified(hit,config,identity,originals):
                return verdict
        for item in invalid:
            if (item.get('ui_profile')!=name or item.get('fixture_address_translation') is not fixture
                    or item.get('caller_invalidate_tracked_bindings_required') is not True or item.get('candidate','missing') is not None
                    or not isinstance(item.get('reason'),str) or not item['reason']
                    or item.get('event_source') not in ('hardware_execute_breakpoint','observation_boundary_failure','cleanup_boundary_failure')
                    or any(item.get(k) is not False for k in ('product_eligible','atomic_frame','lifetime_proven'))):
                return verdict
        if invalid:
            invalid_index=next(i for i,r in enumerate(rows) if r.get('kind')=='ui_lifetime_invalidated')
            if any(r.get('kind')=='ui_probe_hit' for r in rows[invalid_index+1:]) or final.get('observation_success') is not False:
                return verdict
            item=invalid[0]
            if item['event_source']=='hardware_execute_breakpoint':
                if (not armed or not armed[0]<invalid_index or invalid_index!=observation_end
                        or final.get('reason')!='lifetime_observation_invalidated'):
                    return verdict
            elif item['event_source']=='observation_boundary_failure':
                if (final.get('reason')!=item['reason'] or not any(
                        r['kind']=='ui_probe_error' and r['payload'].get('reason')==item['reason']
                        for r in rows[:invalid_index])):
                    return verdict
            else:
                # A cleanup failure cannot accompany this path's independently
                # verified restoration result.
                return verdict
            return {**verdict,'observation_status':'invalidated'}
        reason=final.get('reason')
        if (reason not in ('timeout','hit_limit','cancelled','owner_ended','rejected_hit_limit')
                or any(r.get('kind') in ('ui_probe_error','ui_probe_rejected') for r in rows)
                or reason=='hit_limit' and len(hits)!=identity['max_hits']):
            return verdict
        if not hits:
            if (final.get('observation_success') is not False
                    or final.get('reason') not in ('timeout','cancelled','owner_ended','rejected_hit_limit')
                    or any(r.get('kind') in ('ui_probe_error','ui_probe_rejected') for r in rows)):
                return verdict
            return {**verdict,'observation_status':'no_hit'}
        if reason in ('cancelled','owner_ended'):
            if final.get('observation_success') is not False:
                return verdict
            return {**verdict,'observation_status':'observed_then_stopped'}
        if final.get('observation_success') is not True:
            return verdict
        return {**verdict,'observation_success':True,'observation_status':'observed'}
    except (KeyError,ValueError,TypeError,OverflowError):
        return verdict


def verify_result(rows, config, returncode):
    """Distinguish no attachment, restored target, and valid observations."""
    result = {'no_attach_verified': False, 'restoration_verified': False,
              'observation_success': False, 'hits': 0, 'product_eligible': False,
              'continuous_coverage_verified': False, 'lifetime_proven': False}
    if not isinstance(config, dict) or not isinstance(rows, list):
        return result
    profile = config.get('ui_profile', 'resync-dialog')
    if not isinstance(profile, str) or profile not in ('resync-dialog', *LIFETIME_PROFILES):
        return result
    lifetime = profile in LIFETIME_PROFILES
    if lifetime:
        result.update(ui_profile=profile,observation_status='unverified',continuity_invalidated=False,
                      caller_continuity_gap_on_completion=True,caller_invalidate_tracked_bindings_required=True)
    if (config.get('mode') not in ('owned_game','fixture') or config.get('source') != ('native' if config.get('mode')=='owned_game' else 'fixture')
            or not all(isinstance(config.get(k),str) for k in ('session_id','nonce'))
            or not _recovery_identity(config.get('target'))):
        return result
    if not rows or any(not isinstance(r, dict) or r.get('schema') != 1 or type(r.get('schema')) is not int
                       or r.get('source') != config['source'] or not isinstance(r.get('payload'), dict)
                       for r in rows):
        return result
    if any(any(row['payload'].get(key) != config.get(key) for key in ('mode', 'session_id', 'nonce'))
           for row in rows):
        return result
    final = rows[-1]
    f = final['payload']
    if (final.get('kind') not in ('ui_probe_finished', 'ui_probe_rejected')
            or sum(r.get('kind') in ('ui_probe_finished', 'ui_probe_rejected') for r in rows) != 1
            or f.get('mode') != config['mode'] or f.get('session_id') != config['session_id']
            or f.get('nonce') != config['nonce'] or f.get('product_eligible') is not False):
        return result
    attached = [r for r in rows if r.get('kind') == 'ui_probe_attached']
    saved = [r for r in rows if r.get('kind') == 'ui_probe_thread_saved']
    restored = [r for r in rows if r.get('kind') == 'ui_probe_thread_restored']
    hits = [r for r in rows if r.get('kind') == 'ui_probe_hit']
    if (type(f.get('attach_attempted')) is bool and f.get('attached_once') is False and f.get('no_attach_verified') is True
            and f.get('cleanup_verified') is True
            and not attached and not saved and not restored and not hits
            and not any(r.get('kind') in ('ui_probe_armed', 'ui_probe_cleanup_error', 'ui_probe_cleanup_event',
                'ui_probe_thread_frozen', 'ui_probe_thread_resumed', 'ui_probe_thread_exited', 'ui_probe_thread_disarmed') for r in rows)
            and f.get('dr_modification_attempted') is False and f.get('dr_modified_once') is False):
        return {**result, 'no_attach_verified': True, **({'observation_status':'not_attached'} if lifetime else {})}
    if (final.get('kind') != 'ui_probe_finished' or f.get('attach_attempted') is not True
            or f.get('cleanup_verified') is not True or f.get('detached') is not True
            or f.get('target_exited') is not False or len(attached) != 1
            or any(r.get('kind') == 'ui_probe_cleanup_error' for r in rows)):
        return result
    identities = [r['payload'] for r in rows if r.get('kind') == 'ui_probe_identity']
    if len(identities) != 1:
        return result
    ident, target = identities[0], config['target']
    if not re.fullmatch('[0-9]+', str(ident.get('creation_filetime', ''))):
        return result
    actual = {'pid': ident.get('pid'), 'creation': int(ident.get('creation_filetime', 0)),
              'path': str(ident.get('path', '')).removeprefix('\\\\?\\')}
    if not same_identity(actual, target) or ident.get('sha256') != config['target_sha256']:
        return result
    originals, returned = {}, set()
    for row in rows:
        if row.get('kind') not in ('ui_probe_thread_saved', 'ui_probe_thread_restored'):
            continue
        item = row['payload']
        key = item.get('thread_id'), str(item.get('creation_filetime'))
        regs = item.get('registers')
        if (type(key[0]) is not int or key[0] <= 0 or not re.fullmatch('[0-9]+', key[1])
                or not isinstance(regs, dict) or set(regs) != {'dr0', 'dr1', 'dr2', 'dr3', 'dr6', 'dr7'}
                or any(not isinstance(v, str) or not re.fullmatch(r'0x[0-9a-fA-F]{1,16}', v) for v in regs.values())):
            return result
        if row['kind'] == 'ui_probe_thread_saved':
            if key in originals:
                return result
            originals[key] = regs
        else:
            if key in returned or item.get('verified') is not True or originals.get(key) != regs:
                return result
            returned.add(key)
    if (type(f.get('restored_threads')) is not int or f['restored_threads'] != len(returned)
            or type(f.get('modified_threads_exited')) is not int or f['modified_threads_exited'] < 0
            or not cleanup_lifecycle_verified(rows, f, originals, returned, ident.get('target'))):
        return result
    # A current-owner read failure can coexist with proven restoration. It is
    # an unsuccessful observation, never a reason to erase that distinction.
    success = (returncode == 0 and f.get('observation_success') is True and bool(hits)
               and f.get('hits') == len(hits)
               and all(r['payload'].get('owner_validated') is True
                       and r['payload'].get('product_eligible') is False for r in hits)
               and not any(r.get('kind') in ('ui_probe_error', 'ui_probe_rejected') for r in rows))
    if lifetime:
        semantics = _lifetime_contract(rows, config, ident, originals)
        if semantics['observation_success'] and not success:
            semantics.update(observation_success=False,observation_status='unverified')
        return {**result, **semantics, 'restoration_verified':True,
                'observation_success':success and semantics['observation_success'],'hits':len(hits)}
    legacy_scope = (ident.get('ui_profile','resync-dialog')=='resync-dialog'
                    and f.get('ui_profile','resync-dialog')=='resync-dialog'
                    and all(row['payload'].get('ui_profile','resync-dialog')=='resync-dialog' for row in hits)
                    and not any(row.get('kind')=='ui_lifetime_invalidated' for row in rows))
    return {**result, 'restoration_verified': True, 'observation_success': success and legacy_scope, 'hits': len(hits)}


def cleanup_lifecycle_verified(rows, final, originals, returned, target_site):
    """A restored DR snapshot does not prove pending exceptions were consumed."""
    if any(final.get(key) is not True for key in (
            'cleanup_debug_events_drained', 'cleanup_queue_quiescent', 'suspend_balance_verified')):
        return False
    drained = [r for r in rows if r.get('kind') == 'ui_probe_cleanup_event']
    if (type(final.get('drained_debug_events')) is not int
            or final['drained_debug_events'] != len(drained)):
        return False
    for index, row in enumerate(drained, 1):
        item = row['payload']
        if (item.get('continue_verified') is not True or type(item.get('drain_index')) is not int
                or item['drain_index'] != index
                or item.get('continue_status') not in ('DBG_CONTINUE', 'DBG_EXCEPTION_NOT_HANDLED')
                or type(item.get('consumed_own_exception')) is not bool
                or type(item.get('event_code')) is not int or not 1 <= item['event_code'] <= 9
                or not isinstance(item.get('classification'), str) or not item['classification']):
            return False
        if item['consumed_own_exception'] and (
                item['continue_status'] != 'DBG_CONTINUE' or item['event_code'] != 1
                or item.get('first_chance') is not True or item.get('exception_code') != '0x80000004'
                or not isinstance(target_site, str) or item.get('site') != target_site):
            return False
        if (item.get('exception_code') == '0x80000004' and item.get('site') == target_site
                and not item['consumed_own_exception']):
            return False
    frozen, resumed, exited, modified_exited = {}, set(), set(), set()
    saved_seen, restored_seen, disarmed = set(), set(), set()
    for row in rows:
        kind, item = row.get('kind'), row['payload']
        if kind not in ('ui_probe_thread_saved', 'ui_probe_thread_disarmed', 'ui_probe_thread_restored',
                        'ui_probe_thread_frozen', 'ui_probe_thread_resumed', 'ui_probe_thread_exited'):
            continue
        identity = item.get('thread_id'), str(item.get('creation_filetime'))
        if (type(identity[0]) is not int or identity[0] <= 0
                or not re.fullmatch('[0-9]+', identity[1]) or not 0 < int(identity[1]) < 1 << 64
                or identity in exited):
            return False
        if kind == 'ui_probe_thread_saved':
            saved_seen.add(identity)
            continue
        if kind in ('ui_probe_thread_disarmed', 'ui_probe_thread_restored'):
            phase = 'disarm' if kind == 'ui_probe_thread_disarmed' else 'final'
            current = (*identity, phase)
            if (identity not in saved_seen or current not in frozen or current in resumed
                    or item.get('verified') is not True or item.get('registers') != originals.get(identity)):
                return False
            if phase == 'disarm':
                if identity in disarmed:
                    return False
                disarmed.add(identity)
            else:
                if identity not in disarmed or (*identity, 'disarm') not in resumed or identity in restored_seen:
                    return False
                restored_seen.add(identity)
            continue
        key = (*identity, item.get('phase'))
        if kind != 'ui_probe_thread_exited' and key[2] not in ('disarm', 'final'):
            return False
        if kind == 'ui_probe_thread_frozen':
            before = item.get('suspend_count_before')
            if (key in frozen or type(before) is not int or not 0 <= before < 0xffffffff
                    or type(item.get('private_increment')) is not int or item['private_increment'] != 1):
                return False
            frozen[key] = before
        elif kind == 'ui_probe_thread_resumed':
            if (key not in frozen or key in resumed or item.get('verified') is not True
                    or any(type(item.get(field)) is not int for field in (
                        'prior_count', 'expected_prior_count', 'remaining_count'))
                    or item['prior_count'] != frozen[key] + 1
                    or item['expected_prior_count'] != frozen[key] + 1
                    or item['remaining_count'] != frozen[key]
                    or (identity in saved_seen and key[2] == 'disarm' and identity not in disarmed)
                    or (identity in saved_seen and key[2] == 'final' and identity not in restored_seen)):
                return False
            resumed.add(key)
        else:
            if (identity in exited or type(item.get('was_modified')) is not bool
                    or type(item.get('exit_code')) is not int or not 0 <= item['exit_code'] <= 0xffffffff
                    or not isinstance(item.get('method'), str) or not item['method']):
                return False
            exited.add(identity)
            if item['was_modified']:
                if identity not in originals or identity in returned:
                    return False
                modified_exited.add(identity)
    return (len(modified_exited) == final['modified_threads_exited'] and restored_seen == returned
            and set(originals) == returned | modified_exited
            and all(key in resumed or key[:2] in exited for key in frozen)
            and bool(frozen or exited))


def kernel_api():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    for name, args, result in (
        ('CreateEventW', [ctypes.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR], W.HANDLE),
        ('OpenEventW', [W.DWORD, W.BOOL, W.LPCWSTR], W.HANDLE),
        ('CreateMutexW', [ctypes.c_void_p, W.BOOL, W.LPCWSTR], W.HANDLE),
        ('OpenMutexW', [W.DWORD, W.BOOL, W.LPCWSTR], W.HANDLE),
        ('ReleaseMutex', [W.HANDLE], W.BOOL),
        ('SetEvent', [W.HANDLE], W.BOOL), ('CloseHandle', [W.HANDLE], W.BOOL),
        ('WaitForSingleObject', [W.HANDLE, W.DWORD], W.DWORD),
        ('CreateFileW', [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p, W.DWORD, W.DWORD, W.HANDLE], W.HANDLE),
    ):
        fn = getattr(kernel, name)
        fn.argtypes, fn.restype = args, result
    return kernel


class Events:
    SUFFIXES = ('go', 'cancel', 'armed', 'ready', 'guardian_ready')

    def __init__(self, nonce, *, create=False):
        if not isinstance(nonce, str) or not re.fullmatch('[a-f0-9]{64}', nonce):
            raise ValueError('invalid_operation_nonce')
        self.prefix = 'Local\\EliteUiProbe_' + nonce[:32]
        self.kernel, self.handles, self.mutex = kernel_api(), {}, None
        try:
            for suffix in self.SUFFIXES:
                ctypes.set_last_error(0)
                name = self.prefix + '_' + suffix
                handle = (self.kernel.CreateEventW(None, True, False, name) if create else
                          self.kernel.OpenEventW(0x100002, False, name))
                if not handle:
                    raise ctypes.WinError(ctypes.get_last_error())
                self.handles[suffix] = handle
                if create and ctypes.get_last_error() == 183:
                    raise RuntimeError('operation_event_already_exists')
            ctypes.set_last_error(0)
            self.mutex = (self.kernel.CreateMutexW(None, False, self.prefix + '_start_lock') if create else
                          self.kernel.OpenMutexW(0x100001, False, self.prefix + '_start_lock'))
            if not self.mutex or (create and ctypes.get_last_error() == 183):
                raise RuntimeError('start_mutex_unavailable_or_preexisting')
        except Exception:
            self.close()
            raise

    def signaled(self, suffix):
        value = self.kernel.WaitForSingleObject(self.handles[suffix], 0)
        if value not in (0, 258):
            raise RuntimeError('event_wait_unknown')
        return value == 0

    def signal(self, suffix):
        if not self.kernel.SetEvent(self.handles[suffix]):
            raise ctypes.WinError(ctypes.get_last_error())

    @contextmanager
    def start_lock(self):
        # WAIT_ABANDONED also grants ownership: the dead participant may have
        # signaled go, so read the real manual-reset event under this mutex.
        value = self.kernel.WaitForSingleObject(self.mutex, 1000)
        if value not in (0, 0x80):
            raise RuntimeError('start_mutex_timeout_or_unknown')
        try:
            yield
        finally:
            if not self.kernel.ReleaseMutex(self.mutex):
                raise RuntimeError('start_mutex_release_failed')

    def close(self):
        for handle in self.handles.values():
            self.kernel.CloseHandle(handle)
        self.handles.clear()
        if self.mutex:
            self.kernel.CloseHandle(self.mutex)
            self.mutex = None


class PinnedHelper:
    def __init__(self, path, expected_hash):
        self.path = Path(path).resolve(strict=True)
        if not re.fullmatch('[a-f0-9]{64}', expected_hash):
            raise ValueError('reviewed_helper_hash_required')
        self.kernel = kernel_api()
        self.handle = self.kernel.CreateFileW(str(self.path), 0x80000000, 1, None, 3, 0x80, None)
        if self.handle in (None, ctypes.c_void_p(-1).value):
            self.handle = None
            raise RuntimeError('helper_file_lock_failed')
        try:
            if digest(self.path) != expected_hash:
                raise RuntimeError('helper_hash_changed')
        except Exception:
            self.close()
            raise

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def spawn_with_handles(args, handles, **kwargs):
    startup = subprocess.STARTUPINFO()
    startup.lpAttributeList = {'handle_list': [h.handle for h in handles]}
    return subprocess.Popen(args, close_fds=True, startupinfo=startup,
                            creationflags=subprocess.CREATE_NO_WINDOW, **kwargs)


def stopped(config):
    try:
        value = json.loads((Path(config['session']) / 'stop.json').read_text(encoding='utf-8'))
        return isinstance(value, dict) and value.get('session_id') == config['session_id']
    except (OSError, ValueError):
        return False


def helper_completion(config, helper, target):
    if helper.status() != 'exited':
        return None
    probe = helper.probe()
    try:
        rows = read_operation_records(config['raw_path'], config)
        verdict = verify_result(rows, config, probe.get('exit_code'))
    except Exception as error:
        return {'outcome': 'unverified_helper_exit', 'error': str(error)}
    if (verdict['no_attach_verified'] or verdict['restoration_verified']) and target.status() == 'running' and target.matches():
        return {**verdict, 'outcome': 'not_attached' if verdict['no_attach_verified'] else 'restored_target_alive',
                'helper_exit_code': probe.get('exit_code'), 'target_alive_verified': True}
    return {**verdict, 'outcome': 'unverified_helper_exit', 'helper_exit_code': probe.get('exit_code')}


def contain(target, helper, reason):
    """Target request must be accepted before stopping a potentially hung debugger."""
    report = {'outcome': 'uncontained_failure', 'reason': reason, 'restoration_verified': False,
              'no_attach_verified': False, 'observation_success': False, 'no_pid_reopen': True}
    try:
        request = target.request_termination_native()
        report['target_termination_request'] = request
        if (not request.get('request_accepted') and not request.get('signaled')
                and not request.get('termination_pending_verified')):
            raise RuntimeError('target_termination_not_accepted')
        if helper.status() != 'exited':
            helper_request = helper.request_termination_native()
            report['helper_termination_request'] = helper_request
            if (not helper_request.get('request_accepted') and not helper_request.get('signaled')
                    and not helper_request.get('termination_pending_verified')):
                raise RuntimeError('helper_termination_not_accepted')
        report['helper_exit'] = helper.wait_exit(timeout=3)
        if report['helper_exit'].get('status') != 'exited':
            raise RuntimeError('helper_exit_unverified')
        report['target_exit'] = target.wait_exit(timeout=3)
        if report['target_exit'].get('status') != 'exited':
            raise RuntimeError('target_exit_unverified')
        report['outcome'] = 'contained_by_target_termination'
    except Exception as error:
        report['error'] = str(error)
    return report


def cancel_and_finish(config, events, helper, target, reason, *, grace=CANCEL_GRACE):
    with events.start_lock():
        events.signal('cancel')
        go_was_signaled = events.signaled('go')
    deadline = time.monotonic() + grace
    while helper.status() == 'running' and time.monotonic() < deadline:
        time.sleep(POLL)
    completion = helper_completion(config, helper, target)
    if completion and completion.get('outcome') in ('not_attached', 'restored_target_alive'):
        return {**completion, 'reason': reason}
    if not go_was_signaled:
        # The pinned helper's entry gate never opens in this branch. There is
        # no debugger to detach and no target mutation to roll back.
        request = helper.request_termination_native()
        if request.get('request_accepted') or request.get('signaled'):
            ended = helper.wait_exit(timeout=3)
            if ended.get('status') == 'exited':
                return {'outcome': 'not_started', 'reason': reason, 'no_attach_verified': True,
                        'go_never_signaled': True, 'restoration_verified': False, 'observation_success': False}
    return contain(target, helper, reason)


def finish_safely(config, events, helper, target, reason):
    try:
        return cancel_and_finish(config, events, helper, target, reason)
    except Exception as error:
        # Unknown event/mutex state cannot prove that attachment never began.
        # Preserve capability-based containment even when cancellation fails.
        return contain(target, helper, reason + ':cancel_failed:' + str(error))


def guardian_exit_attempt(guardian):
    """Keep unknown request/wait results visible; callers retain the handle."""
    before = guardian.probe()
    if before.get('status') == 'exited':
        return {'verified': True, 'exit': before}
    request = guardian.request_termination_native()
    ended = guardian.wait_exit(timeout=3)
    return {'verified': ended.get('status') == 'exited', 'request': request, 'exit': ended}


def retain_uncontained(config, report, target, helper, path):
    """Do not let normal Python teardown silently discard recovery authority."""
    while report.get('outcome') == 'uncontained_failure':
        report['recovery_handles_retained'] = True
        save_cleanup_report(path, report)
        time.sleep(.25)
        report = contain(target, helper, report.get('reason', 'retry_containment'))
    return report


def guardian_main(config_path):
    config = json.loads(Path(config_path).read_text(encoding='utf-8'))
    job = Path(config['job'])
    handles, events = [], None
    report = None
    try:
        for key in ('target', 'helper', 'runner'):
            cap = OwnedProcessHandle.from_inherited(config['handles'][key], config[key],
                                                    termination=key != 'runner', read_memory=False)
            handles.append(cap)
        target, helper, runner = handles
        events = Events(config['nonce'])
        if (config.get('schema') != 1 or config.get('product_eligible') is not False
                or any(item.status() != 'running' or not item.matches() for item in handles)
                or Path(config_path).resolve() != (job / 'guardian-config.json').resolve()):
            raise RuntimeError('guardian_capability_or_manifest_unverified')
        # All capabilities and the recovery loop exist before this signal.
        save_json(job / 'guardian-ready.json', {'nonce': config['nonce'], 'session_id': config['session_id'],
                    'target': target.identity, 'helper': helper.identity, 'runner': runner.identity})
        began = time.monotonic()
        events.signal('guardian_ready')
        while True:
            completion = helper_completion(config, helper, target)
            if completion and completion.get('outcome') in ('not_attached', 'restored_target_alive'):
                report = completion
                break
            reason = None
            if helper.status() != 'running':
                reason = 'helper_exited_without_verified_cleanup'
            elif runner.status() != 'running':
                reason = 'runner_ended_or_unknown'
            elif stopped(config) or events.signaled('cancel'):
                reason = 'stop_requested'
            elif time.monotonic() - began >= SUPERVISION_LIMIT:
                reason = 'guardian_absolute_deadline'
            if reason:
                report = finish_safely(config, events, helper, target, reason)
                break
            time.sleep(POLL)
    except Exception as error:
        report = {'outcome': 'guardian_start_failed', 'error': str(error), 'restoration_verified': False}
        if len(handles) >= 2 and events is not None:
            report = finish_safely(config, events, handles[1], handles[0], 'guardian_exception:' + str(error))
    finally:
        if report is not None and len(handles) >= 2:
            report = retain_uncontained(config, report, handles[0], handles[1], job / 'guardian-result.json')
            report['target_state'] = handles[0].probe()
            report['helper_state'] = handles[1].probe()
            report['supervision_finished'] = report['helper_state']['status'] == 'exited'
        if report is not None:
            report.update(schema=1, session_id=config['session_id'], nonce=config['nonce'], product_eligible=False,
                          reporter='guardian', guardian_self_exit_verified=False)
            save_cleanup_report(job / 'guardian-result.json', report)
        if events:
            events.close()
        for item in handles:
            item.close()
    return 0 if report and report['outcome'] in ('not_started', 'not_attached', 'restored_target_alive') else 2


class UiEventOperation:
    """One synchronous worker operation; guardian survives worker termination."""
    def __init__(self, project, session, target, *, publish=None):
        self.project, self.session, self.target = Path(project), Path(session), target
        self.publish = publish or (lambda value: None)
        self.helper = self.guardian = self.owner = None
        self.helper_child = self.guardian_child = None
        self.events = self.pinned = None
        self.report = None
        self.streams = []
        self.config = None

    def run(self, request, stop, *, _fixture=None, _on_ready=None, _on_armed=None):
        """Fixture hooks are private tests; the public CLI cannot select them."""
        if _fixture is None and not LIVE_GAME_ENABLED:
            raise RuntimeError('live_ui_event_disabled_pending_debug_exception_fix')
        arguments = request_arguments(request) if _fixture is None else _fixture['arguments']
        profile = request['owner_kind'] if _fixture is None else _fixture.get('ui_profile','resync-dialog')
        if not isinstance(profile,str) or profile not in ('resync-dialog',*LIFETIME_PROFILES):
            raise ValueError('invalid_operation_profile')
        lifetime = profile in LIFETIME_PROFILES
        if _fixture is not None and lifetime:
            _lifetime_address(_fixture['target_rva'])
        if stop.is_set():
            return {'outcome': 'not_started', 'reason': 'stop_before_start', 'product_eligible': False,
                    'no_attach_verified': True, 'completion_verified': True}
        if not self.target.can_terminate or self.target.status() != 'running' or not self.target.matches():
            raise RuntimeError('owned_game_capability_required')
        job = self.session / 'ui-events' / uuid.uuid4().hex
        job.mkdir(parents=True)
        nonce = uuid.uuid4().hex + uuid.uuid4().hex if _fixture is None else _fixture['nonce']
        helper_path = (self.project / (LIFETIME_HELPER_RELATIVE if lifetime else HELPER_RELATIVE)) if _fixture is None else Path(_fixture['path'])
        helper_hash = (LIFETIME_HELPER_SHA256 if lifetime else HELPER_SHA256) if _fixture is None else _fixture['hash']
        target_hash = GAME_SHA256 if _fixture is None else _fixture['hash']
        self.config = config = {'schema': 1, 'job': str(job), 'session': str(self.session),
            'session_id': self.session.name, 'nonce': nonce, 'target': self.target.identity,
            'target_sha256': target_hash, 'helper_sha256': helper_hash, 'product_eligible': False,
            'mode': 'owned_game' if _fixture is None else 'fixture',
            'source': 'native' if _fixture is None else 'fixture', 'raw_path': str(job / 'native.jsonl'),
            'ui_profile': profile, 'fixture_address_translation': bool(_fixture is not None and lifetime),
            'continuous_coverage_verified': False}
        if lifetime:
            if _fixture is None:
                config.update(max_ms=request.get('max_ms',2000),max_hits=request.get('max_hits',8))
            else:
                values=dict(zip(arguments[::2],arguments[1::2]))
                config.update(max_ms=int(values.get('--max-ms','2000')),max_hits=int(values.get('--max-hits','8')),
                              fixture_target_rva=_fixture['target_rva'])
        try:
            self.pinned = PinnedHelper(helper_path, helper_hash)
            self.events = Events(nonce, create=True)
            self.owner = OwnedProcessHandle.current_readonly()
            config['runner'] = self.owner.identity
            arguments = ['--probe-owned-game' if _fixture is None else '--probe-fixture',
                '--pid', str(self.target.identity['pid']), '--expected-creation', str(self.target.identity['creation']),
                '--expected-path', self.target.identity['path'], '--expected-sha256', target_hash,
                '--nonce', nonce, '--session-id', self.session.name,
                '--owner-pid', str(self.owner.identity['pid']), '--owner-creation', str(self.owner.identity['creation']),
                '--owner-path', self.owner.identity['path'], '--start-event', self.events.prefix + '_go',
                '--start-timeout-ms', '10000', *arguments]
            inherited = [self.target.duplicate(read_memory=True), self.owner.duplicate()]
            try:
                arguments += ['--target-handle', str(inherited[0].handle), '--owner-handle', str(inherited[1].handle)]
                raw, errors = open(config['raw_path'], 'xb'), open(job / 'native.stderr', 'xb')
                self.streams += [raw, errors]
                self.helper_child = spawn_with_handles([str(helper_path), *arguments], inherited,
                    stdin=subprocess.DEVNULL, stdout=raw, stderr=errors)
                self.helper = OwnedProcessHandle.from_child(self.helper_child, termination=True)
            finally:
                for cap in inherited:
                    cap.close()
            config['helper'] = self.helper.identity
            inherited = [self.target.duplicate(termination=True), self.helper.duplicate(termination=True), self.owner.duplicate()]
            try:
                config['handles'] = dict(zip(('target', 'helper', 'runner'), (c.handle for c in inherited)))
                save_json(job / 'guardian-config.json', config)
                log = open(job / 'guardian.stderr', 'xb')
                self.streams.append(log)
                self.guardian_child = spawn_with_handles([sys.executable, str(self.project / 'research.py'),
                    '_ui-guardian', str(job / 'guardian-config.json')], inherited,
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log)
                self.guardian = OwnedProcessHandle.from_child(self.guardian_child, termination=True)
            finally:
                for cap in inherited:
                    cap.close()
            metadata = {k: v for k, v in config.items() if k != 'handles'}
            metadata['guardian'] = self.guardian.identity
            save_json(job / 'job.json', metadata)
            self.publish(metadata)
            began = time.monotonic()
            armed_seen = False
            while True:
                if self.guardian.status() != 'running':
                    completion = helper_completion(config, self.helper, self.target)
                    if completion and completion['outcome'] in ('not_attached', 'restored_target_alive'):
                        self.report = completion
                    elif self.target.status() == 'exited' and self.helper.status() == 'exited':
                        self.report = {'outcome': 'contained_by_target_termination', 'restoration_verified': False,
                                       'target_exit': self.target.probe(), 'helper_exit': self.helper.probe()}
                    else:
                        self.report = finish_safely(config, self.events, self.helper, self.target, 'guardian_ended_or_unknown')
                    break
                if not self.events.signaled('go') and self.events.signaled('ready') and self.events.signaled('guardian_ready'):
                    ready = json.loads((job / 'guardian-ready.json').read_text(encoding='utf-8'))
                    if (ready.get('nonce') != nonce or ready.get('session_id') != self.session.name
                            or any(not same_identity(ready.get(k), config[k]) for k in ('target', 'helper', 'runner'))):
                        raise RuntimeError('guardian_readiness_mismatch')
                    if _on_ready:
                        _on_ready(self)
                    with self.events.start_lock():
                        if (not stop.is_set() and not self.events.signaled('cancel')
                                and self.guardian.status() == 'running' and self.helper.status() == 'running'):
                            self.events.signal('go')
                if not armed_seen and self.events.signaled('armed'):
                    armed_seen = True
                    if _on_armed:
                        _on_armed(self)
                if stop.is_set() or time.monotonic() - began > SUPERVISION_LIMIT + 2:
                    self.report = finish_safely(config, self.events, self.helper, self.target,
                                                    'worker_stop' if stop.is_set() else 'worker_absolute_deadline')
                    break
                time.sleep(POLL)
        except Exception as error:
            if self.helper and self.events:
                self.report = finish_safely(config, self.events, self.helper, self.target, 'worker_exception:' + str(error))
            else:
                # No path can have signaled go before capability acquisition.
                # Popen itself still owns the original creation handle.
                if self.helper_child and self.helper_child.poll() is None:
                    self.helper_child.terminate()
                    self.helper_child.wait(timeout=3)
                self.report = {'outcome': 'not_started', 'reason': str(error), 'restoration_verified': False, 'no_attach_verified': True}
        finally:
            if self.report is None:
                self.report = {'outcome': 'uncontained_failure', 'reason': 'worker_finalization_unknown'}
            if self.helper:
                self.report = retain_uncontained(config, self.report, self.target, self.helper, job / 'result.json')
            # The guardian may be hung. It is safe to release it only after the
            # helper has exited and target non-attachment/restore/exit is proven.
            if self.guardian and self.guardian.status() != 'exited' and self.report['outcome'] != 'uncontained_failure':
                try:
                    self.events.signal('cancel')
                except Exception as error:
                    self.report['guardian_cancel_error'] = str(error)
                deadline = time.monotonic() + CANCEL_GRACE
                while self.guardian.status() == 'running' and time.monotonic() < deadline:
                    time.sleep(POLL)
                if self.guardian.status() != 'exited':
                    cleanup = guardian_exit_attempt(self.guardian)
                    while not cleanup['verified']:
                        self.report.update(completion_verified=False, supervision_finished=False,
                                           recovery_handles_retained=True, guardian_cleanup=cleanup)
                        save_cleanup_report(job / 'result.json', self.report)
                        try:
                            self.publish({**metadata, 'recovery_pending': 'guardian_exit_unverified'})
                        except Exception:
                            pass
                        time.sleep(.25)
                        cleanup = guardian_exit_attempt(self.guardian)
                    self.report['guardian_cleanup'] = cleanup
            elif self.guardian_child and self.guardian is None:
                # Failed capability duplication still leaves Popen's original
                # child handle. The helper is already proven safe above.
                try:
                    self.guardian_child.wait(timeout=CANCEL_GRACE)
                except subprocess.TimeoutExpired:
                    self.guardian_child.terminate()
                    self.guardian_child.wait(timeout=3)
            self.report.update(schema=1, session_id=self.session.name, nonce=nonce, job=str(job), recovery_handles_retained=False,
                               product_eligible=False, atomic_frame=False, lifetime_proven=False,
                               ui_profile=profile,continuous_coverage_verified=False)
            self.report['target_state'] = self.target.probe()
            self.report['helper_state'] = self.helper.probe() if self.helper else None
            self.report['guardian_state'] = self.guardian.probe() if self.guardian else None
            self.report['completion_verified'] = (
                (not self.helper_child or self.helper_child.poll() is not None)
                and (not self.guardian_child or self.guardian_child.poll() is not None))
            self.report['supervision_finished'] = self.report['completion_verified']
            save_cleanup_report(job / 'result.json', self.report)
            for cap in (self.helper, self.guardian, self.owner):
                if cap:
                    cap.close()
            for child in (self.helper_child, self.guardian_child):
                if child and child.poll() is not None:
                    child.wait()
            for stream in self.streams:
                stream.close()
            if self.events:
                self.events.close()
            if self.pinned:
                self.pinned.close()
        return self.report


def _recovery_identity(value):
    return (isinstance(value, dict)
            and type(value.get('pid')) is int and 0 < value['pid'] <= 0xffffffff
            and type(value.get('creation')) is int and 0 < value['creation'] < 1 << 64
            and isinstance(value.get('path'), str) and bool(value['path']) and '\0' not in value['path'])


def valid_process_report(proof, expected, status):
    if (not isinstance(proof, dict) or not _recovery_identity(proof.get('identity'))
            or not _recovery_identity(expected) or status not in ('running', 'exited')
            or not same_identity(proof['identity'], expected)
            or proof.get('handle_verified') is not True or proof.get('method') != 'owned_handle_wait'
            or proof.get('status') != status):
        return False
    if status == 'exited':
        return (proof.get('running') is False and proof.get('signaled') is True
                and type(proof.get('exit_code')) is int and 0 <= proof['exit_code'] <= 0xffffffff)
    return (proof.get('running') is True and proof.get('signaled') is False and proof.get('exit_code') is None)


def recovery_report_verified(result, metadata):
    """Saved outcome labels cannot substitute for original-handle evidence."""
    if (not isinstance(result, dict) or not isinstance(metadata, dict)
            or not isinstance(metadata.get('nonce'), str) or not re.fullmatch('[a-f0-9]{64}', metadata['nonce'])
            or not isinstance(metadata.get('session_id'), str) or not metadata['session_id']
            or result.get('nonce') != metadata['nonce'] or result.get('session_id') != metadata['session_id']
            or result.get('product_eligible') is not False or result.get('supervision_finished') is not True
            or result.get('recovery_handles_retained') is True
            or not valid_process_report(result.get('helper_state'), metadata.get('helper'), 'exited')):
        return False
    if result.get('reporter') != 'guardian':
        if (result.get('completion_verified') is not True
                or not valid_process_report(result.get('guardian_state'), metadata.get('guardian'), 'exited')):
            return False
    outcome = result.get('outcome')
    if outcome == 'contained_by_target_termination':
        return (result.get('restoration_verified') is False
                and valid_process_report(result.get('target_state'), metadata.get('target'), 'exited'))
    if not valid_process_report(result.get('target_state'), metadata.get('target'), 'running'):
        return False
    if outcome == 'not_started':
        return result.get('no_attach_verified') is True and result.get('go_never_signaled') is True
    if outcome not in ('not_attached', 'restored_target_alive'):
        return False
    try:
        # The raw file is anchored in this validated job; never follow a report
        # path to an unrelated capture or use an old process's final JSONL.
        rows = read_operation_records(Path(metadata['job']) / 'native.jsonl', metadata)
        verdict = verify_result(rows, metadata, result['helper_state']['exit_code'])
        needed = 'no_attach_verified' if outcome == 'not_attached' else 'restoration_verified'
        return result.get(needed) is True and verdict[needed] is True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def recovery_status(state, session, *, timeout=18):
    """The CLI waits for the existing guardian; it never kills a debugger PID."""
    unverified = {'complete': False, 'outcome': 'ui_event_job_unverified'}
    if not isinstance(state, dict):
        return unverified
    if 'ui_event_job' not in state:
        return {'complete': True, 'outcome': 'not_used'}
    metadata = state['ui_event_job']
    if (not isinstance(metadata, dict) or not isinstance(metadata.get('job'), str)
            or not metadata['job'] or '\0' in metadata['job']
            or not isinstance(state.get('session_id'), str) or not state['session_id']
            or not _recovery_identity(metadata.get('target')) or not _recovery_identity(state.get('game'))):
        return unverified
    try:
        session = Path(session).resolve()
        job = Path(metadata['job']).resolve()
    except (OSError, ValueError, TypeError):
        return unverified
    if (job.parent != session / 'ui-events' or not re.fullmatch('[a-f0-9]{32}', job.name)
            or metadata.get('session_id') != state.get('session_id')
            or not same_identity(metadata.get('target'), state.get('game'))):
        return unverified
    deadline = time.monotonic() + timeout
    while True:
        for name in ('result.json', 'guardian-result.json'):
            try:
                result = json.loads((job / name).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if recovery_report_verified(result, metadata):
                return {'complete': True, 'outcome': result['outcome'], 'result': result, 'report': str(job / name)}
        if time.monotonic() >= deadline:
            return {'complete': False, 'outcome': 'ui_event_recovery_pending', 'job': str(job)}
        time.sleep(.05)
