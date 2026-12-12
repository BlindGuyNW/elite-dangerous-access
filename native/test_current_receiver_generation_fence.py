"""Invented endpoints exercise the real native decoder, fence and role compiler."""
from hashlib import sha256
from io import StringIO
from queue import Queue
from threading import RLock
from types import SimpleNamespace
from unittest.mock import patch
import struct
import unittest

from native.as3_catalog import BUILD_ID
from native.fixtures.current_focus_children_wire_test_fixture import Peer
from native.current_menu_probe import Limits
from native.current_read_fence import CurrentReadFence
from native.current_receiver_generation_fence import _FACTORY_SLOTS, transition
from native.module_watch import ModuleWatchReads, ModuleWatchSession


RECEIVER = 0x30000
BASE = 0x10000000
OWNER_KEYS = tuple((RECEIVER+8,40,slot,RECEIVER|2,0x40) for slot in (0x40000,0x50000))
PREFIX = struct.pack('<I4x4Q', 7, 0x60000, 0x70000, 0x80001, 0x60000)
MODULE_KEY = (0x600,8)
MODULE = b'codebyte'


def generation(raw, value):
    output = bytearray(raw)
    output[24] = (output[24]&~3) | value
    return bytes(output)


def fixture(*, opted=True, change=None):
    s = object.__new__(ModuleWatchSession)
    s.game={'pid': 7, 'creation': 8, 'path': 'C:/invented/game.exe'}
    s.build_id=BUILD_ID;s.module_base=BASE;s.module_size=104906752
    s.command_id=100;s.pending_commands=0;s.packet_id=None;s.closed=False
    s.connection_failed=False;s._pipelined=None;s.lock=RLock();s.messages=Queue()
    s.timeout=.01;s.observer=None;s.log=StringIO()
    s._buffered_raw_chars=None
    peer=Peer(s,{})
    s.child=SimpleNamespace(stdin=peer,poll=lambda:None)
    io=ModuleWatchReads(s,Limits(max_requests=100,max_seconds=1))
    io.count=50;io.module_packet_id=1
    io.saved=dict.fromkeys(OWNER_KEYS,PREFIX)
    io.modules={MODULE_KEY:MODULE,**{(rva,8):struct.pack('<Q',BASE+target) for rva,target in _FACTORY_SLOTS}}
    result={'kind':'addressless_registered_ui_research','complete':True,'build_id':BUILD_ID,
        'product_eligible':False,'candidate_count':1,'request_count':io.count,'game':dict(s.game),
        'candidates':[{}],'module_base':hex(BASE),'packet_start':{'packet_id':1,'pending':True,'validated':False,
            'mapping_validation':'packet_observed_pages_ranges_end_pending_v3'},
        'packet_end':{'packet_id':1,'validated':True,'pending':False,'commands':io.count,
            'mapping_validation':'packet_observed_pages_initial_ranges_and_end_v3',
            'anchor_validation':'per_request_and_end','identity_and_file_verified_at_end':True}}
    if change is not None:
        change(io,result)
    for (address,size,slot,owner,span),raw in io.saved.items():
        peer.q(slot,owner);peer.put(address,raw)
    for (rva,size),raw in io.modules.items():
        peer.put(BASE+rva,raw)
    for (address,vt,fields),values in io.objects.items():
        peer.q(address,BASE+vt)
        for (off,size),raw in values.items():
            peer.put(address+off,raw)
    # Source parser and current static code are covered separately by exact
    # R91 replay. These fixtures invent their own physical role and image.
    image_proof=((*MODULE_KEY,sha256(MODULE).hexdigest()),)
    with patch('native.current_receiver_generation_fence._candidate_keys',return_value=OWNER_KEYS),             patch('native.current_receiver_generation_fence._MODULE_HASHES',image_proof):
        plan=CurrentReadFence(io,result,_receiver_generation=opted)
    return s,peer,plan


class ReceiverGenerationFenceTests(unittest.TestCase):
    def setUp(self):
        process=patch('subprocess.Popen',side_effect=AssertionError('process_forbidden'))
        process.start()
        self.addCleanup(process.stop)

    def test_default_off_keeps_original_exact_failure(self):
        s,peer,plan=fixture(opted=False)
        self.assertFalse(plan._receiver_keys)
        peer.put(RECEIVER+8,generation(PREFIX,2))
        value=plan.check(s)
        self.assertFalse(value['complete'])
        self.assertEqual(value['error']['message'],'current_read_fence_dependency_bytes_changed')
        self.assertEqual(peer.ends,0)

    def test_same_owned_generation_can_advance_once_and_never_regress(self):
        s,peer,plan=fixture()
        self.assertEqual(plan._receiver_keys,OWNER_KEYS)
        initial=plan.check(s)
        self.assertTrue(initial['complete'],initial)
        self.assertTrue(initial['all_original_dependency_bytes_equal'])
        self.assertEqual(initial['receiver_generation_rechecked_owners'],0)
        peer.put(RECEIVER+8,generation(PREFIX,2))
        events=[]
        value=plan.check(s,emit=events.append)
        self.assertTrue(value['complete'],value)
        self.assertEqual(value['receiver_generation_rechecked_owners'],2)
        self.assertFalse(value['all_original_dependency_bytes_equal'])
        self.assertFalse(value['all_structural_dependency_bytes_equal'])
        self.assertTrue(value['all_non_receiver_generation_structural_bytes_equal'])
        self.assertEqual(value['packet_end']['commands'],plan.request_count+2)
        self.assertEqual(value['checked_bytes'],plan.byte_count+80)
        self.assertEqual(value['packet_start']['max_commands'],plan.request_count+2)
        self.assertEqual(peer.ends,2)
        self.assertEqual([tuple(r['request']) for r in events if
            r.get('phase')=='receiver_generation_late_recheck' and r['event']=='attempt'],
            list(reversed(OWNER_KEYS)))
        self.assertTrue(plan.check(s)['complete'])
        peer.put(RECEIVER+8,PREFIX)
        revert=plan.check(s)
        self.assertFalse(revert['complete'])
        self.assertIn('reverted',revert['error']['message'])
        self.assertEqual(peer.ends,3)

    def test_zero_cold_requires_one_current_increment_and_never_two(self):
        def zero(io,result):
            io.saved.update(dict.fromkeys(OWNER_KEYS,generation(PREFIX,0)))
        s,peer,plan=fixture(change=zero)
        peer.put(RECEIVER+8,generation(PREFIX,1))
        result=plan.check(s)
        self.assertTrue(result['complete'],result)
        self.assertEqual(result['receiver_generation_rechecked_owners'],2)
        peer.put(RECEIVER+8,generation(PREFIX,2))
        self.assertFalse(plan.check(s)['complete'])
        self.assertEqual(peer.ends,1)
        self.assertFalse(transition(PREFIX,generation(PREFIX,0)))

    def test_receiver_reserve_coexists_with_independent_name_counter(self):
        addr=0x72000
        name_key=(addr,40,0x71000,addr,40)
        name=PREFIX
        with patch('native.current_root_name_counter_fence._compile_root_name_counters',
                   return_value={name_key:addr}):
            s,peer,plan=fixture(change=lambda io,r:io.saved.update({name_key:name}))
        peer.put(RECEIVER+8,generation(PREFIX,2))
        peer.put(addr,name[:24]+struct.pack('<I',18)+name[28:])
        result=plan.check(s)
        self.assertTrue(result['complete'],result)
        self.assertEqual(result['expected_request_count'],plan.request_count+3)
        self.assertEqual(result['packet_end']['commands'],plan.request_count+3)
        self.assertEqual(result['receiver_generation_rechecked_owners'],2)
        self.assertEqual(result['root_method_name_counter_rechecked_owners'],1)
        self.assertFalse(result['all_non_receiver_generation_structural_bytes_equal'])
        self.assertFalse(result['all_non_counter_structural_bytes_equal'])

    def test_unapproved_transitions_collector_pointer_and_other_bytes_rejected(self):
        for raw in (generation(PREFIX,0),generation(PREFIX,3),*(
                PREFIX[:i]+bytes([PREFIX[i]^4])+PREFIX[i+1:] for i in range(40))):
            with self.subTest(raw=raw.hex()):
                self.assertFalse(transition(PREFIX,raw))
        for before in (generation(PREFIX,0),generation(PREFIX,2),generation(PREFIX,3),
                       b'\0'*4+PREFIX[4:], b'\x00\x00\x40\x00'+PREFIX[4:]):
            self.assertFalse(transition(before,generation(PREFIX,2)))

    def test_first_and_second_owner_disagreement_retires(self):
        s,peer,plan=fixture()
        def before(kind,args):
            if kind=='read' and tuple(map(int,args))==OWNER_KEYS[1]:
                peer.put(RECEIVER+8,generation(PREFIX,2))
        peer.before=before
        value=plan.check(s)
        self.assertFalse(value['complete'])
        self.assertIn('alias_disagrees',value['error']['message'])
        self.assertTrue(plan.retired)
        self.assertEqual(peer.ends,0)

    def test_late_full_read_changed_retires_before_end(self):
        s,peer,plan=fixture()
        peer.put(RECEIVER+8,generation(PREFIX,2))
        count=0
        def before(kind,args):
            nonlocal count
            if kind=='read' and tuple(map(int,args))==OWNER_KEYS[1]:
                count+=1
                if count==2:
                    peer.put(RECEIVER+8,b'\x08'+generation(PREFIX,2)[1:])
        peer.before=before
        value=plan.check(s)
        self.assertFalse(value['complete'])
        self.assertEqual(value['error']['message'],'current_read_fence_dependency_bytes_changed')
        self.assertEqual(peer.ends,0)

    def test_owner_slot_and_same_native_end_remain_required(self):
        for failure in ('initial_owner','end_owner','end_receipt'):
            s,peer,plan=fixture()
            peer.put(RECEIVER+8,generation(PREFIX,2))
            if failure=='initial_owner':
                peer.q(OWNER_KEYS[0][2],0x90000)
            elif failure=='end_owner':
                peer.before=lambda kind,args:peer.q(OWNER_KEYS[0][2],0x90000) if kind=='end' else None
            else:
                original=s.end
                s.end=lambda:{**original(),'commands':50}
            with self.subTest(failure=failure):
                result=plan.check(s)
                self.assertFalse(result['complete'])
                self.assertTrue(plan.retired)
                self.assertNotIn('validation_completed_at',result)
                self.assertEqual(peer.ends,int(failure!='initial_owner'))

    def test_role_rejects_third_alias_owner_slot_object_overlap_and_changed_code(self):
        address=RECEIVER+32
        cases={
            'extra_alias':lambda io,r:io.saved.update({(address,8,0x41000,RECEIVER|2,0x40):PREFIX[24:32]}),
            'owner_alias':lambda io,r:io.saved.update({(0x80000,8,address,0x80000,8):b'datahere'}),
            'object_field':lambda io,r:io.objects.update({(RECEIVER,0x80,((32,8),)):{(32,8):PREFIX[24:32]}}),
            'changed_code':lambda io,r:io.modules.update({MODULE_KEY:b'bad-code'}),
            'no_code':lambda io,r:io.modules.pop(MODULE_KEY),
            'bad_module_anchor':lambda io,r:io.modules.update({(_FACTORY_SLOTS[0][0],8):bytes(8)}),
            'cold_end_mismatch':lambda io,r:r['packet_end'].update(commands=51),
        }
        for label,change in cases.items():
            with self.subTest(label=label):
                _,_,plan=fixture(change=change)
                self.assertFalse(plan._receiver_keys)
                self.assertEqual(plan._receiver_recheck_budget,0)

    def test_budget_and_echo_cannot_relax_native_validation(self):
        s,peer,plan=fixture()
        self.assertFalse(plan.check(s,max_seconds=1.0)['complete'])
        self.assertFalse(peer.commands)
        s,peer,plan=fixture()
        begin=s.begin
        s.begin=lambda *args:{**begin(*args),'max_elapsed_ms':751}
        result=plan.check(s)
        self.assertFalse(result['complete'])
        self.assertIn('native_start_unverified',result['error']['message'])
        self.assertEqual(len(peer.commands),1)


if __name__=='__main__':
    unittest.main()
