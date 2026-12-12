import unittest
from unittest.mock import patch
from native.current_children_recipe import _read_current_children,_finish_children_packets,ChildrenUnsupported
from native.module_watch import ModuleWatchReads
from native.current_menu_probe import Limits
from native.fixtures.current_focus_children_test_fixture import whole_fixture,move
from native.current_focus_children_refresh import refresh_focus_children
class Additional(unittest.TestCase):
 def test_old_base_segments_never_executed(self):
  s,c,r=whole_fixture();move(s,r);r._base_recipe._segments=()
  with patch('time.monotonic',lambda:s.now):v=refresh_focus_children(r,s,c,clock=lambda:s.now)
  self.assertTrue(v.complete,v.to_record());self.assertTrue(v.to_record()['single_actual_native_end'])
 def test_pre_begin_request_budget_blocks_begin(self):
  s,c,r=whole_fixture();move(s,r)
  with patch('time.monotonic',lambda:s.now),patch('native.current_focus_children_refresh.MAX_REQUESTS',5):v=refresh_focus_children(r,s,c,clock=lambda:s.now)
  self.assertFalse(v.complete);self.assertIn('budget',v.to_record()['error']['message']);self.assertIsNone(s.packet_id);self.assertTrue(r._retired)
 def test_begin_invalid_marks_owned_cleanup(self):
  s,c,r=whole_fixture();s.bad_begin=True
  with patch('time.monotonic',lambda:s.now):v=refresh_focus_children(r,s,c,clock=lambda:s.now)
  self.assertFalse(v.complete);self.assertTrue(v.to_record()['collector_cleanup_required']);self.assertTrue(r._retired)
 def test_fence_revocation_during_end_discard_all_output(self):
  s,c,r=whole_fixture();move(s,r)
  def hook():
   if s.count and s.count==s.limit:r._fence.retire()
  s.hook=hook
  with patch('time.monotonic',lambda:s.now):v=refresh_focus_children(r,s,c,clock=lambda:s.now)
  self.assertFalse(v.complete);self.assertIsNone(v.focus);self.assertNotIn('children_group',v.to_record());self.assertTrue(r._retired)
if __name__=='__main__':unittest.main(verbosity=2)
