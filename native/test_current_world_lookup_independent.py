"""Independent instruction-byte and foreign target checks."""
import unittest, struct
from native import current_world_activity as mod
from native.test_current_world_lookup_boundary import LookupMemory

class Independent(unittest.TestCase):
 def test_all_eight_reviewed_instruction_bytes_gate_before_new_slot(self):
  for n in range(8):
   with self.subTest(offset=n):
    m=LookupMemory();raw=bytearray(m.modules[mod.CONTEXT_RESULT_SLOT20]);raw[n]^=1;m.modules[mod.CONTEXT_RESULT_SLOT20]=bytes(raw)
    with self.assertRaisesRegex(ValueError,"reviewed_leaf_result_slot20_instruction_changed"):m.collect()
    self.assertFalse(any(q[0]==m.slot for q in m.requests))
 def test_unaligned_foreign_vtable_or_foreign_slot0_remains_unknown(self):
  for case in ("unaligned", "low_target"):
   with self.subTest(case=case):
    m=LookupMemory()
    if case=="unaligned":m.pack(m.lookup,"<Q",m.module_base+m.lookup_table+1)
    else:m.modules[m.lookup_table]=struct.pack("<Q",m.module_base+mod.TEXT_START-1)
    x=m.collect();b=x["context_boundary"]
    self.assertIn(b["state"],("leaf_result_lookup_vtable_outside_reviewed_image","leaf_result_lookup_slot0_outside_reviewed_text"))
    self.assertNotIn("lookup_slot0_prefix_hex",b);self.assertIsNone(x["current_world"]);self.assertIs(x["product_eligible"],False)

if __name__=="__main__":unittest.main(verbosity=2)

