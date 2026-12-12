"""Pure wire/helper regressions. Fake Popen, pipes and queues; no process execution."""
from io import StringIO
from queue import Queue
from threading import RLock
from types import SimpleNamespace
import json
import unittest
from unittest.mock import patch

from elite_access.observation_context import FenceRejected
from native.module_watch import ModuleWatchSession,ModuleWatchReads
from native.focus_input_scope import ScopeReads
from native.focus_manager_domain import DomainReader
from native.current_home_read import _check_root
from native.input_route_gate import GateReads
from native.current_menu_probe import Limits
from native.registered_ui_acquisition import _GuardedSession
from elite_access.native_client import NativeReadError


class FakePipe:
    def __init__(self,session):
        self.session=session;self.command_id=1;self.writes=[];self.commands=[]
        self.mutate=None;self.fail_after=None;self.flush_fail=False;self.out_of_order=False
    def write(self,text):
        self.writes.append(text)
        for i,line in enumerate(text.splitlines()):
            if self.fail_after is not None and i>=self.fail_after:raise OSError('partial_write')
            self.command_id+=1
            word,*args=line.split();args=tuple(map(int,args))
            assert word=='read';self.commands.append(args)
            address,size,slot,owner,span=args
            payload={'command_id':self.command_id+int(self.out_of_order),'pid':7,'creation_filetime':'9',
                'build_id':'b'*64,'packet_id':1,'pending':True,'validated':False,
                'mapping_validation':'packet_observed_pages_ranges_end_pending_v3',
                'address':hex(address),'size':size,'bytes_hex':bytes([address%256])*size,
                'owner_address':hex(slot),'expected_owner':hex(owner),
                'double_read_equal':True,'owner_anchor_checked':True}
            payload['bytes_hex']=payload['bytes_hex'].hex()
            if self.mutate:self.mutate(args,payload)
            self.session.messages.put(json.dumps({'schema':1,'source':'native','kind':'native_pending_sample',
                'payload':payload})+'\n')
        return len(text)
    def flush(self):
        if self.flush_fail:raise OSError('flush_failed')


def session():
    # No __enter__, process identity lookup, disk log, pump thread or binary.
    s=object.__new__(ModuleWatchSession)
    s.lock=RLock();s.closed=False;s.connection_failed=False;s._pipelined=None
    s.game={'pid':7,'creation':9};s.build_id='b'*64;s.module_base=0x140000000;s.module_size=8192
    s.packet_id=1;s.command_id=1;s.pending_commands=0;s._packet_command_limit=256
    s.messages=Queue();s.log=StringIO();s.observer=None;s.timeout=.01;s._buffered_raw_chars=None
    pipe=FakePipe(s)
    fake=SimpleNamespace(stdin=pipe,poll=lambda:None)
    with patch('subprocess.Popen',return_value=fake) as popen:
        s.child=popen(['synthetic-no-process'])
        popen.assert_called_once()
    return s,pipe


class Tests(unittest.TestCase):
    def setUp(self):
        guard=patch('subprocess.Popen',side_effect=AssertionError('real process forbidden'))
        guard.start();self.addCleanup(guard.stop)
        self.now=0.0
        timer=patch('time.monotonic',side_effect=lambda:self.now)
        timer.start();self.addCleanup(timer.stop)

    def setup_reader(self,cls=ScopeReads,batch=True,count=4,maximum=100,guarded=False):
        s,pipe=session();events=[]
        control=SimpleNamespace(stopped=False)
        def check():
            if control.stopped:raise ValueError('control_stopped')
        control.check=check
        io=ModuleWatchReads(_GuardedSession(s,control) if guarded else s,
            Limits(max_requests=128,max_seconds=3),events.append)
        io.phase='focus_input_scope'
        if not batch:io.batch_heap_recheck=None
        r=(ScopeReads(io.read,0x10000,maximum,3,batch_recheck=io.batch_heap_recheck)
            if cls is ScopeReads else GateReads(io,0x10000,maximum,3))
        keys=[(0x3000+i,1,0x2000,0x3000,64) for i in range(count)]
        for key in keys:r.read(*key)
        pipe.writes.clear();pipe.commands.clear();events.clear()
        return s,pipe,io,r,keys,events,control

    def cannot_reuse(self,s,pipe,key):
        before=len(pipe.writes)
        with self.assertRaisesRegex(NativeReadError,'connection_failed'):s.read(*key)
        self.assertEqual(len(pipe.writes),before)
        self.assertIsNone(s._pipelined)

    def test_serial_vs_pipeline_exact_real_wire_and_producer_events(self):
        for cls in (ScopeReads,GateReads):
            with self.subTest(cls=cls):
                observations=[]
                for batch in (False,True):
                    s,p,io,r,keys,events,_=self.setup_reader(cls,batch=batch)
                    r.finish()
                    self.assertEqual(p.commands,list(reversed(keys)))
                    self.assertEqual((r.count,io.count,s.pending_commands),(8,8,8))
                    self.assertEqual(s.messages.qsize(),0);self.assertFalse(s.connection_failed)
                    observations.append([{k:v for k,v in row.items() if k!='at'} for row in events
                        if row['event']!='dispatched'])
                    self.assertEqual([len(w.splitlines()) for w in p.writes],[4] if batch else [1]*4)
                self.assertEqual(*observations)

    def test_sixteen_cap_and_reverse_tail(self):
        s,p,io,r,keys,events,_=self.setup_reader(count=20)
        r.finish();self.assertEqual(p.commands,list(reversed(keys)))
        self.assertEqual([len(w.splitlines()) for w in p.writes],[16,4])

    def test_ordered_values_preserve_requests_bytes_and_packet_counters(self):
        s, pipe, io, _, keys, _, _ = self.setup_reader(count=20)
        self.assertEqual(io.read_heap_values(keys, guard=lambda: None),
                         tuple(bytes([i]) for i in range(20)))
        self.assertEqual(pipe.commands, keys)
        self.assertEqual([len(write.splitlines()) for write in pipe.writes], [16, 4])
        self.assertEqual((s.command_id, s.pending_commands, io.count), (41, 40, 40))

    def test_ordered_values_drain_dispatched_group_before_reporting_changed_bytes(self):
        s, pipe, io, _, keys, _, _ = self.setup_reader(count=20)

        def mutate(key, payload):
            if key == keys[1]:
                payload['bytes_hex'] = 'ff'

        pipe.mutate = mutate
        with self.assertRaisesRegex(ValueError, 'packet_value_changed'):
            io.read_heap_values(keys, guard=lambda: None)
        self.assertEqual(pipe.commands, keys[:16])
        self.assertEqual((s.command_id, s.pending_commands, io.count), (37, 36, 36))
        self.assertTrue(s.messages.empty())
        self.assertFalse(s.connection_failed)

    def test_new_input_stops_the_next_group_after_consuming_in_flight_replies(self):
        s, pipe, io, _, keys, _, _ = self.setup_reader(count=20)

        def guard():
            if pipe.commands:
                raise FenceRejected('input_changed_before_packet')

        with self.assertRaisesRegex(FenceRejected, 'input_changed_before_packet'):
            io.read_heap_values(keys, guard=guard)
        self.assertEqual(pipe.commands, keys[:16])
        self.assertEqual((s.command_id, s.pending_commands, io.count), (37, 36, 36))
        self.assertTrue(s.messages.empty())
        self.assertFalse(s.connection_failed)

    def test_local_and_global_remaining_budget_prevents_speculative_send(self):
        for local in (True,False):
            with self.subTest(local=local):
                s,p,io,r,keys,events,_=self.setup_reader(maximum=6 if local else 100)
                if not local:io.limits=Limits(max_requests=6,max_seconds=3)
                with self.assertRaises(ValueError):r.finish()
                self.assertEqual(p.commands,[keys[3],keys[2]])
                self.assertEqual([len(w.splitlines()) for w in p.writes],[1,1])
                self.assertFalse(s.connection_failed)
                self.assertTrue(s.packet_id is not None) # Producer must clean up failed packet.

    def test_local_and_global_expiry_before_dispatch_writes_nothing(self):
        for local in (True,False):
            with self.subTest(local=local):
                s,p,io,r,keys,events,_=self.setup_reader()
                if local:r.started=-4
                else:io.started=-4
                with self.assertRaisesRegex(ValueError,'deadline|time_budget'):r.finish()
                self.assertEqual(p.writes,[])

    def test_value_owner_and_response_order_failure_poison_real_session(self):
        for fault in ('value','owner','order'):
            with self.subTest(fault=fault):
                s,p,io,r,keys,events,_=self.setup_reader()
                def mutate(key,payload):
                    if key==keys[2]:payload['bytes_hex' if fault=='value' else 'expected_owner']='ff' if fault=='value' else '0x4000'
                if fault=='order':p.out_of_order=True
                else:p.mutate=mutate
                with self.assertRaises((ValueError,NativeReadError)):r.finish()
                self.assertTrue(s.connection_failed);self.assertGreater(s.messages.qsize(),0)
                self.cannot_reuse(s,p,keys[0])

    def test_partial_write_and_flush_error_poison_without_consuming_responses(self):
        for fault in ('partial','flush'):
            with self.subTest(fault=fault):
                s,p,io,r,keys,events,_=self.setup_reader()
                if fault=='partial':p.fail_after=1
                else:p.flush_fail=True
                with self.assertRaises(OSError):r.finish()
                self.assertTrue(s.connection_failed);self.assertGreater(s.messages.qsize(),0)
                self.cannot_reuse(s,p,keys[0])

    def test_deadline_or_stop_after_send_poison_before_first_consume(self):
        for stop in (False,True):
            with self.subTest(stop=stop):
                s,p,io,r,keys,events,control=self.setup_reader(guarded=True)
                def emit(row):
                    events.append(row)
                    if row['event']=='dispatched':
                        if stop:control.stopped=True
                        else:self.now=3.0
                io.emit=emit
                with self.assertRaisesRegex(ValueError,'deadline|control_stopped'):r.finish()
                self.assertEqual(p.commands,list(reversed(keys)))
                self.assertEqual(s.pending_commands,4)
                self.assertTrue(s.connection_failed);self.cannot_reuse(s,p,keys[0])
                self.now=0

    def test_preencoding_bad_span_sends_nothing(self):
        s,p,io,r,keys,events,_=self.setup_reader()
        r.dependencies[(0x4000,1,0x2000,0x3000,64)]=b'x'
        with self.assertRaisesRegex(ValueError,'watch_read_invalid'):r.finish()
        self.assertEqual(p.writes,[]);self.assertFalse(s.connection_failed)

    def test_discovery_must_reject_instead_of_returning_cached_values(self):
        s,p,io,r,keys,events,_=self.setup_reader()
        io.phase='discovery'
        with self.assertRaisesRegex(ValueError,'uncached|discovery'):r.finish()
        self.assertEqual(p.writes,[])

    def test_no_pipeline_serial_path_still_fresh(self):
        s,p,io,r,keys,events,_=self.setup_reader()
        s.pipeline_reads=None;r.finish()
        self.assertEqual(p.commands,list(reversed(keys)))
        self.assertEqual([len(w.splitlines()) for w in p.writes],[1]*4)

    def setup_nested_readers(self, cls=ScopeReads, *, batch=True):
        s, pipe, io, scope, _, events, _ = self.setup_reader(cls, batch=batch, count=0)
        static = DomainReader(scope.read, scope.base, 100, 3, batch_recheck=scope.child_batch_recheck)
        domain = DomainReader(static.read, scope.base, 100, 3, batch_recheck=static.child_batch_recheck)
        keys = [(0x3000 + i, 1, 0x2000, 0x3000, 64) for i in range(4)]
        for key in keys:
            domain.read(*key)
        pipe.writes.clear()
        pipe.commands.clear()
        events.clear()
        return s, pipe, io, scope, static, domain, keys, events

    def test_nested_recheck_preserves_exact_requests_and_comparisons(self):
        for cls in (ScopeReads, GateReads):
            serial_events = None
            for batch in (False, True):
                with self.subTest(reader=cls, batch=batch):
                    s, pipe, io, scope, static, domain, keys, events = self.setup_nested_readers(cls, batch=batch)
                    domain.finish()
                    self.assertEqual(pipe.commands, list(reversed(keys)))
                    self.assertEqual([len(write.splitlines()) for write in pipe.writes], [4] if batch else [1] * 4)
                    self.assertEqual((scope.count, static.count, domain.count, io.count, s.pending_commands), (8,) * 5)
                    comparable = [{key: value for key, value in event.items() if key != 'at'}
                                  for event in events if event['event'] != 'dispatched']
                    if batch:
                        self.assertEqual(comparable, serial_events)
                        self.assertFalse(s.connection_failed)
                    else:
                        serial_events = comparable

    def test_nested_recheck_respects_ancestor_budget_and_deadline_before_dispatch(self):
        for fault in ('budget', 'deadline'):
            with self.subTest(fault=fault):
                _, pipe, _, scope, static, domain, keys, _ = self.setup_nested_readers()
                if fault == 'budget':
                    scope.maximum = 6
                else:
                    static.started = -4
                with self.assertRaisesRegex(ValueError, 'read_limit|deadline'):
                    domain.finish()
                self.assertEqual(pipe.commands, list(reversed(keys))[:2] if fault == 'budget' else [])
                self.assertEqual([len(write.splitlines()) for write in pipe.writes],
                                 [1, 1] if fault == 'budget' else [])

    def test_nested_recheck_rejects_changed_bytes_in_dispatched_batch(self):
        s, pipe, _, _, _, domain, keys, _ = self.setup_nested_readers()

        def mutate(key, payload):
            if key == keys[2]:
                payload['bytes_hex'] = 'ff'

        pipe.mutate = mutate
        with self.assertRaisesRegex(ValueError, 'packet_value_changed'):
            domain.finish()
        self.assertTrue(s.connection_failed)
        self.cannot_reuse(s, pipe, keys[0])

    def test_home_root_groups_reads_in_order_and_drains_a_semantic_mismatch(self):
        keys = [(0x3000 + i, 1, 0x2000, 0x3000, 64) for i in range(4)]
        checks = [('read', key, bytes([key[0] % 256]), 'exact') for key in keys]
        for changed in (False, True):
            with self.subTest(changed=changed):
                s, pipe = session()
                io = ModuleWatchReads(s, Limits(max_requests=128, max_seconds=3))
                trial = checks.copy()
                if changed:
                    trial[0] = ('read', keys[0], b'\xff', 'exact')
                    with self.assertRaisesRegex(ValueError, 'current_resource_changed'):
                        _check_root(io, trial, lambda: None)
                else:
                    _check_root(io, trial, lambda: None)
                self.assertEqual(pipe.commands, keys)
                self.assertEqual(len(pipe.writes), 1)
                self.assertTrue(s.messages.empty())
                self.assertFalse(s.connection_failed)

    def test_home_root_drains_bytes_changed_since_first_pass(self):
        keys = [(0x3000 + i, 1, 0x2000, 0x3000, 64) for i in range(20)]
        checks = [('read', key, bytes([key[0] % 256]), 'exact') for key in keys]
        s, pipe = session()
        io = ModuleWatchReads(s, Limits(max_requests=128, max_seconds=3))
        _check_root(io, checks, lambda: None)
        pipe.commands.clear()

        def change_first(args, payload):
            if args == keys[0]:
                payload['bytes_hex'] = 'ff'

        pipe.mutate = change_first
        with self.assertRaisesRegex(ValueError, 'packet_value_changed:0x3000:1'):
            _check_root(io, checks, lambda: None)
        self.assertEqual(pipe.commands, keys[:s.max_pipeline_reads])
        self.assertEqual(io.saved[keys[0]], b'\x00')
        self.assertTrue(s.messages.empty())
        self.assertFalse(s.connection_failed)


if __name__ == '__main__':
    unittest.main()
