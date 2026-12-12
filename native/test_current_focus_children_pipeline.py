"""Actual frozen protocol/decoder, invented native peer and no process access."""
from pathlib import Path
import random
from types import SimpleNamespace
import importlib.util,json,sys,unittest
from unittest.mock import patch
from native.current_focus_recipe import _ColdByteRanges, _ColdBytes, FocusRecipeUnsupported
from native.fixtures.current_focus_children_wire_test_fixture import fixture
from native.fixtures.current_focus_children_test_fixture import move
from native import current_focus_children_refresh as optimized
from native.fixtures import current_focus_children_serial_test_reference as serial

class Clock:
    value=0.0
    def __call__(self):return self.value

class PipelineTests(unittest.TestCase):
    def setUp(self):
        p=patch('subprocess.Popen',side_effect=AssertionError('process forbidden'));p.start();self.addCleanup(p.stop)
    def run_one(self,fn=optimized.refresh_focus_children,**kw):
        s,c,r,peer=fixture(**kw);move(s,r)
        events=[];result=fn(r,s,c,emit=events.append)
        return s,c,r,peer,events,result
    def cannot_reuse(self,s,peer):
        count=len(peer.writes)
        with self.assertRaisesRegex(Exception,'connection_failed'):s.read(0x10028,8,0x8000,0x10000,0x90)
        self.assertEqual(len(peer.writes),count)
    def test_all_commands_spans_values_and_request_order_equal_serial(self):
        old=self.run_one(serial.refresh_focus_children,extra_fixed=40)
        new=self.run_one(extra_fixed=40)
        self.assertTrue(old[-1].complete,old[-1].to_record());self.assertTrue(new[-1].complete,new[-1].to_record())
        self.assertEqual(old[3].commands[0][1][-1],'750')
        self.assertEqual(new[3].commands[0][1][-1],'1000')
        self.assertEqual(old[3].commands[0][1][:-1],new[3].commands[0][1][:-1])
        self.assertEqual(old[3].commands[1:],new[3].commands[1:])
        fields=('event','request_id','phase','kind','request','collector_command_id_expected')
        normalize=lambda rows:[{k:r.get(k) for k in fields} for r in rows if r.get('event')!='dispatched']
        self.assertEqual(normalize(old[4]),normalize(new[4]))
        a,b=old[-1].to_record(),new[-1].to_record()
        self.assertEqual(a['focus'],b['focus'])
        self.assertEqual(b['local_owner_check_policy'],
            'typed_raw_identity_per_read_and_original_full_entry_end_v1')
        for child in a['children_group']['children']:
            self.assertNotIn('local_owner_policy',child)
        for child in b['children_group']['children']:
            self.assertEqual(child.pop('local_owner_policy'),b['local_owner_check_policy'])
        # Only the explicit local-owner policy differs. Native requests,
        # owner spans, returned values, end markers and all other fields agree.
        self.assertEqual(a['children_group'],b['children_group'])
        self.assertEqual(new[3].ends,1);self.assertFalse(new[0].connection_failed)
        self.assertTrue(all(2<=len(w)<=16 for w in new[3].writes if len(w)>1))
        self.assertEqual(b['fixed_pipeline_reads'],sum(len(w) for w in new[3].writes if len(w)>1))
        self.__class__.success=b
    def test_wrong_queue_and_counter_drift_fail_inside_group(self):
        for mode in ('queue','counter'):
            with self.subTest(mode=mode):
                s,c,r,p=fixture();move(s,r)
                def emit(event):
                    if event.get('event')=='dispatched':
                        if mode=='queue':s._pipelined[0]='wrong-queued-command'
                        else:s.pending_commands+=1
                result=optimized.refresh_focus_children(r,s,c,emit=emit)
                self.assertFalse(result.complete);self.assertIn('fixed_pipeline_accounting',result.to_record()['error']['message'])
                self.assertTrue(s.connection_failed);self.assertTrue(r._retired);self.assertEqual(p.ends,0)
                self.cannot_reuse(s,p)
    def test_partial_write_flush_and_response_order_poison_real_adapter(self):
        for mode in ('partial','flush_fail','wrong_response'):
            with self.subTest(mode=mode):
                s,c,r,p=fixture();move(s,r);setattr(p,mode,True)
                result=optimized.refresh_focus_children(r,s,c)
                self.assertFalse(result.complete,result.to_record());self.assertTrue(s.connection_failed)
                self.assertTrue(r._retired);self.assertEqual(p.ends,0);self.cannot_reuse(s,p)
    def test_numerically_equal_float_command_or_io_count_is_rejected(self):
        for field in ('command_id','io_count'):
            with self.subTest(field=field):
                s,c,r,p=fixture();move(s,r);ios=[]
                original=optimized.ModuleWatchReads.__init__
                def capture(io,*args,**kwargs):original(io,*args,**kwargs);ios.append(io)
                def emit(event):
                    if event.get('event')=='dispatched':
                        if field=='command_id':s.command_id=float(s.command_id)
                        else:ios[-1].count=float(ios[-1].count)
                with patch.object(optimized.ModuleWatchReads,'__init__',capture):
                    result=optimized.refresh_focus_children(r,s,c,emit=emit)
                self.assertFalse(result.complete);self.assertIn('fixed_pipeline_accounting_disagrees',result.to_record()['error']['message'])
                self.assertTrue(s.connection_failed);self.assertEqual(p.ends,0)
    def test_stop_or_deadline_after_dispatch_never_mints_partial_success(self):
        for mode in ('stop','deadline'):
            with self.subTest(mode=mode):
                clock=Clock()
                with patch('time.monotonic',side_effect=clock):
                    s,c,r,p=fixture(guarded=True);move(s,r)
                    def emit(event):
                        if event.get('event')=='dispatched':
                            if mode=='stop':p.control.stopped=True
                            else:clock.value=1.0
                    result=optimized.refresh_focus_children(r,s,c,emit=emit,clock=clock)
                self.assertFalse(result.complete);self.assertTrue(s.connection_failed)
                self.assertEqual(p.ends,0);self.assertTrue(r._retired)
                self.assertNotIn('children_group',result.to_record())
                p.control.stopped=False;self.cannot_reuse(s,p)
    def test_deadline_before_dispatch_sends_no_fixed_group(self):
        clock=Clock()
        with patch('time.monotonic',side_effect=clock):
            s,c,r,p=fixture();move(s,r)
            def emit(event):
                if event.get('phase')=='children:4' and event.get('event')=='completed' and event.get('request_id')==130:clock.value=1.0
            result=optimized.refresh_focus_children(r,s,c,emit=emit,clock=clock)
        self.assertFalse(result.complete);self.assertFalse(any(len(w)>1 for w in p.writes));self.assertEqual(p.ends,0)
    def test_remaining_byte_budget_checked_before_send(self):
        s,c,r,p=fixture();move(s,r)
        with patch.object(optimized,'MAX_BYTES',4*1024*1024):
            def emit(event):
                if event.get('phase')=='children:4' and event.get('event')=='completed' and event.get('request_id')==130:optimized.MAX_BYTES=1
            result=optimized.refresh_focus_children(r,s,c,emit=emit)
        self.assertFalse(result.complete);self.assertIn('fixed_pipeline_dispatch_budget',result.to_record()['error']['message'])
        self.assertFalse(any(len(w)>1 for w in p.writes));self.assertEqual(p.ends,0)
    def test_fixed_changed_byte_still_fails_after_early_send(self):
        s,c,r,p=fixture();move(s,r)
        def hook(kind,args):
            if kind=='read' and int(args[0])==0x60000:p.put(0x60000,b'X')
        p.before=hook;result=optimized.refresh_focus_children(r,s,c)
        self.assertFalse(result.complete);self.assertIn('fixed_dependency_changed',result.to_record()['error']['message'])
        self.assertTrue(s.connection_failed);self.assertEqual(p.ends,0)
    def test_serial_fallback_is_fresh_and_same_owned(self):
        s,c,r,p=fixture();move(s,r);s.max_pipeline_reads=1
        result=optimized.refresh_focus_children(r,s,c)
        self.assertTrue(result.complete,result.to_record());self.assertEqual(result.to_record()['fixed_pipeline_reads'],0)
        self.assertFalse(any(len(w)>1 for w in p.writes))
    def test_quantized_elapsed_exit_is_separate_from_last_success(self):
        clock=Clock()
        with patch('time.monotonic',side_effect=clock):
            s,c,r,p=fixture();move(s,r)
            def emit(event):
                if event.get('event')=='dispatched':clock.value=1.0
            result=optimized.refresh_focus_children(r,s,c,clock=clock,emit=emit)
        d=result.to_record();self.assertFalse(result.complete)
        self.assertEqual(d['elapsed_seconds'],1.0);self.assertLess(d['last_successful_elapsed_seconds'],1.0)
        self.assertIn('phase_perf_seconds',d);self.assertIn('phase_cpu_seconds',d)

class IntervalTests(unittest.TestCase):
    def test_sorted_spans_match_bytewise_reference_on_aliases_adjacency_and_gaps(self):
        rng = random.Random(114)
        base = (1 << 46) - 1000
        full = rng.randbytes(400)
        blocks = []
        for start in range(0, 350, 11):
            length = rng.randrange(0, 28)
            blocks.append((base + start, full[start:start + length]))
        blocks += [(base+380,b'abc'), (base+383,b'def'), (base+382,b'cde')]
        rng.shuffle(blocks)
        reference = {start + offset: value for start, raw in blocks for offset, value in enumerate(raw)}
        ranges = _ColdByteRanges(blocks)
        for offset in range(-1, 391):
            for size in (0, 1, 2, 7, 24, 50):
                address = base + offset
                expected = (bytes(reference[address+i] for i in range(size))
                            if all(address+i in reference for i in range(size)) else None)
                self.assertEqual(ranges.read(address, size), expected)

    def test_conflicts_across_owner_types_and_missing_bytes_are_still_rejected(self):
        io = SimpleNamespace(saved={(0x10000,2,0x20000,0x10000,2):b'ab'},
            objects={(0x10001,0x30000,((0,2),)):{(0,2):b'bc'}},
            modules={(0x1002,2):b'cd'}, session=SimpleNamespace(module_base=0xf000))
        cold = _ColdBytes(io)
        self.assertEqual(cold.get(0x10000,4),b'abcd')
        with self.assertRaisesRegex(FocusRecipeUnsupported,'cold_bytes_missing'):
            cold.get(0x10000,5)
        io.modules[(0x1002,2)] = b'xd'
        with self.assertRaisesRegex(FocusRecipeUnsupported,'cold_overlapping_bytes_changed'):
            _ColdBytes(io)
