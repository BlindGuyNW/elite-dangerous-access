import io
import threading
import unittest

from native.test_current_children_recipe import Fixture
from native.current_children_recipe import ChildrenUnsupported, _packet_accounting
from native.module_watch import ModuleWatchReads, ModuleWatchSession
from native.current_menu_probe import Limits
OLD=(0x4000,8,0x3010,0x4000,0xe8)
class Independent(unittest.TestCase):
    def fresh(self):
        f=Fixture();f.array(0x7000,[0x5000,0x8000,0x9000,0x4000]);f.fresh();return f
    def test_old_after_pending_rejected(self):
        f=self.fresh();pending=f.read();f.io.read(*OLD)
        with self.assertRaisesRegex(ChildrenUnsupported,'old_membership_anchor'):f.finish(pending)
        self.assertEqual(f.session.ends,1)
    def test_other_io_before_rejected(self):
        f=self.fresh();other=ModuleWatchReads(f.session,Limits(max_requests=12000,max_seconds=20));other.phase='outer';other.read(*OLD)
        with self.assertRaisesRegex(ChildrenUnsupported,'packet_io_accounting'):f.read()
    def test_direct_session_read_before_during_after_rejected(self):
        for stage in ('before','during','after'):
            with self.subTest(stage=stage):
                f=self.fresh()
                if stage=='before':f.session.read(*OLD)
                if stage=='during':
                    def inject(n,key):
                        if n==2:
                            f.session.before=None;f.session.read(*OLD)
                    f.session.before=inject
                if stage in ('before','during'):
                    with self.assertRaisesRegex(ChildrenUnsupported,'packet_io_accounting'):f.read()
                else:
                    pending=f.read();f.session.read(*OLD)
                    with self.assertRaisesRegex(ChildrenUnsupported,'packet_io_accounting'):f.finish(pending)
                self.assertEqual(f.session.ends,1)
    def test_queued_pipeline_before_and_after_rejected(self):
        for stage in ('before','after'):
            with self.subTest(stage=stage):
                f=self.fresh()
                if stage=='before':
                    f.session._pipelined=[]
                    with self.assertRaisesRegex(ChildrenUnsupported,'packet_io_accounting'):f.read()
                else:
                    pending=f.read();f.session._pipelined=[]
                    with self.assertRaisesRegex(ChildrenUnsupported,'packet_io_accounting'):f.finish(pending)
                self.assertEqual(f.session.ends,1)
    def test_same_io_unrelated_checked_read_remains_valid(self):
        f=self.fresh();pending=f.read();f.io.read(0x4000,8,0x7030,0x4000,0xe8);r=f.finish(pending)
        self.assertTrue(r['complete']);self.assertTrue(r['single_io_packet_accounting_verified'])
    def test_real_session_counter_protocol_with_fake_transport(self):
        session=object.__new__(ModuleWatchSession)
        session.game={'pid':1,'creation':2};session.build_id='b'*64
        session.command_id=0;session.packet_id=None;session.pending_commands=0
        session.closed=False;session.connection_failed=False;session._pipelined=None
        session.lock=threading.RLock()
        class Child:
            def __init__(self):self.stdin=io.StringIO()
            def poll(self):return None
        session.child=Child()
        def next_record():
            cmd=session.command_id
            common={'command_id':cmd,'pid':1,'creation_filetime':'2','build_id':session.build_id}
            if cmd==1:
                return {'kind':'native_packet_started','payload':common | {'packet_id':1,'pending':True,'validated':False,'max_commands':20,'max_elapsed_ms':1000,'mapping_validation':'packet_observed_pages_ranges_end_pending_v3'}}
            if cmd in (2,3):
                return {'kind':'native_pending_sample','payload':common | {'packet_id':1,'pending':True,'validated':False,'mapping_validation':'packet_observed_pages_ranges_end_pending_v3','address':'0x3000','size':1,'owner_address':'0x2000','expected_owner':'0x3000','double_read_equal':True,'owner_anchor_checked':True,'bytes_hex':'61'}}
            return {'kind':'native_packet_finished','payload':common | {'packet_id':1,'validated':True,'pending':False,'commands':2,'first_command_id':2,'last_command_id':3,'mapping_validation':'packet_observed_pages_initial_ranges_and_end_v3','anchor_validation':'per_request_and_end','identity_and_file_verified_at_end':True,'atomic_snapshot':False,'aba_excluded':False}}
        session._next=next_record
        session.begin(20,1000);watch=ModuleWatchReads(session,Limits(max_requests=20,max_seconds=3));watch.phase='owned'
        watch.read(0x3000,1,0x2000,0x3000,8);_packet_accounting(watch,1)
        session.read(0x3000,1,0x2000,0x3000,8)
        with self.assertRaisesRegex(ChildrenUnsupported,'packet_io_accounting'):_packet_accounting(watch,1)
        end=session.end()
        self.assertEqual((end['commands'],end['first_command_id'],end['last_command_id'],session.command_id),(2,2,3,4))
    def test_direct_read_during_end_rejected(self):
        f=self.fresh();pending=f.read();end=f.session.end
        def injected():f.session.read(*OLD);return end()
        f.session.end=injected
        with self.assertRaisesRegex(ChildrenUnsupported,'packet_io_accounting'):f.finish(pending)

if __name__ == '__main__':
    unittest.main()
