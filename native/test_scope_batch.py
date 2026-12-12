from contextlib import contextmanager
import unittest
from unittest.mock import patch
from native.module_watch import ModuleWatchReads
from native.current_menu_probe import Limits
from native.focus_input_scope import ScopeReads
from native.input_route_gate import GateReads

class Session:
    max_pipeline_reads=16
    packet_id=1
    command_id=0
    def __init__(self):
        self.calls=[]; self.groups=[]; self.failed=False; self.mutate=None
    @contextmanager
    def pipeline_reads(self, requests):
        self.groups.append(requests)
        try: yield True
        except BaseException:
            self.failed=True
            raise
    def read(self,*key):
        self.calls.append(key); self.command_id+=1
        if key[2] != 0x2000 or key[3] != 0x3000 or key[4] != 64:
            raise ValueError('owner_invalid')
        if self.mutate and self.mutate(key): return b'x'
        return b'a'
    def module_read(self,*key): return b'm'*key[1]
    def object_fields(self,address,vt,fields): return {k:b'o'*k[1] for k in fields}

class Tests(unittest.TestCase):
    def setup_reader(self, cls=ScopeReads, phase='scope', maximum=100):
        session=Session(); events=[]; io=ModuleWatchReads(session,Limits(max_requests=100,max_seconds=3),events.append); io.phase=phase
        reader=(cls(io.read,0x10000,maximum,3,batch_recheck=io.batch_heap_recheck)
                if cls is ScopeReads else cls(io,0x10000,maximum,3))
        keys=[(0x3000+i,1,0x2000,0x3000,64) for i in range(4)]
        for key in keys: reader.read(*key)
        session.calls.clear(); return session,io,reader,keys,events
    def test_both_helpers_reverse_order_and_count(self):
        for cls in (ScopeReads,GateReads):
            with self.subTest(cls=cls):
                session,io,r,keys,events=self.setup_reader(cls);r.finish()
                self.assertEqual(session.calls,list(reversed(keys)));self.assertEqual(r.count,8);self.assertEqual(io.count,8)
                self.assertEqual(session.groups,[tuple(('read',k) for k in reversed(keys))])
    def test_changed_middle_rejects_and_marks_connection(self):
        session,io,r,keys,_=self.setup_reader();session.mutate=lambda k:k==keys[2]
        with self.assertRaisesRegex(ValueError,'changed'):r.finish()
        self.assertTrue(session.failed);self.assertEqual(session.calls, [keys[3],keys[2]])
    def test_owner_failure_marks_connection(self):
        session,io,r,keys,_=self.setup_reader(); original=session.read
        def bad(*key):
            if key==keys[2]: raise ValueError('owner_invalid')
            return original(*key)
        session.read=bad
        with self.assertRaisesRegex(ValueError,'owner_invalid'):r.finish()
        self.assertTrue(session.failed)
    def test_bad_range_rejected(self):
        session,io,r,keys,_=self.setup_reader();r.dependencies[(0x4000,1,0x2000,0x3000,64)]=b'a'
        with self.assertRaisesRegex(ValueError,'bounds'):r.finish()
        self.assertTrue(session.failed)
    def test_local_budget_prevents_dispatch_and_logs_failure(self):
        session,io,r,keys,events=self.setup_reader(maximum=6)
        with self.assertRaisesRegex(ValueError,'read_limit'):r.finish()
        self.assertEqual(session.groups,[]);self.assertEqual(session.calls,[keys[3],keys[2]])
    def test_discovery_rejected_without_dispatch_or_reads(self):
        session,io,r,keys,_=self.setup_reader(phase='discovery')
        old_count=io.count
        with self.assertRaisesRegex(ValueError,'heap_recheck_discovery_cache_forbidden'): r.finish()
        self.assertEqual(session.groups,[])
        self.assertEqual(session.calls,[])
        self.assertEqual(io.count,old_count)
    def test_no_pipeline_fallback(self):
        session,io,r,keys,_=self.setup_reader();session.pipeline_reads=None;r.finish()
        self.assertEqual(session.calls,list(reversed(keys)))
    def test_deadline_before_send(self):
        session,io,r,keys,_=self.setup_reader()
        with patch.object(r,'deadline',side_effect=ValueError('deadline')):
            with self.assertRaisesRegex(ValueError,'deadline'):r.finish()
        self.assertEqual(session.groups,[])
    def test_global_budget_prevents_group_dispatch(self):
        session,io,r,keys,events=self.setup_reader()
        io.limits=Limits(max_requests=6,max_seconds=3)
        with self.assertRaisesRegex(ValueError,'request_budget_exceeded'): r.finish()
        self.assertEqual(session.groups,[])
        self.assertEqual(session.calls,[keys[3],keys[2]])
        self.assertEqual(events[-1]['event'],'failed')
    def test_deadline_during_group_discards_remaining(self):
        session,io,r,keys,_=self.setup_reader()
        calls=0
        def deadline():
            nonlocal calls
            calls+=1
            if calls==5: raise ValueError('deadline')
        with patch.object(r,'deadline',side_effect=deadline):
            with self.assertRaisesRegex(ValueError,'deadline'): r.finish()
        self.assertEqual(len(session.groups),1)
        self.assertTrue(session.failed)
        self.assertLess(len(session.calls),4)
    def test_groups_are_capped_at_sixteen(self):
        session=Session();io=ModuleWatchReads(session,Limits(max_requests=100,max_seconds=3));io.phase='scope'
        r=ScopeReads(io.read,0x10000,100,3,batch_recheck=io.batch_heap_recheck)
        keys=[(0x3000+i,1,0x2000,0x3000,64) for i in range(20)]
        for key in keys:r.read(*key)
        session.calls.clear();r.finish()
        self.assertEqual(session.calls,list(reversed(keys)))
        self.assertEqual([len(group) for group in session.groups],[16,4])
    def test_transport_failure(self):
        session,io,r,keys,_=self.setup_reader()
        @contextmanager
        def fail(requests):
            raise OSError('send_failed')
            yield
        session.pipeline_reads=fail
        with self.assertRaisesRegex(OSError,'send_failed'):r.finish()
        self.assertEqual(session.calls,[])
