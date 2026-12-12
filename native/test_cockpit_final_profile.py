"""Exercise the final/initial constructor layout distinction with owned fixtures."""
from pathlib import Path
import struct
import sys
import unittest


from native.test_cockpit_world_context import Memory
from native import current_world_activity as world


INITIAL_PRIMARY, INITIAL_CONTEXT = 0x53368c0, 0x53368f0
FINAL_PRIMARY, FINAL_CONTEXT = 0x53369f0, 0x5336a20


def make_memory(primary, context):
    memory = Memory()
    # The fixed simulated runtime objects do not derive their vptr values
    # from the production constants, so the old profile is detectable.
    memory.pack(memory.cockpit, '<2Q', memory.module_base + primary, memory.module_base + context)
    for table in (INITIAL_CONTEXT, FINAL_CONTEXT):
        memory.modules[table] = struct.pack('<Q', memory.module_base + world.CONTEXT_LEAF)
    return memory


class FinalConstructorProfileTests(unittest.TestCase):
    def test_published_receiver_rejoins_only_final_primary_and_context(self):
        memory = make_memory(FINAL_PRIMARY, FINAL_CONTEXT)
        result = memory.collect()
        proof = result['context_boundary']
        self.assertEqual(proof['cockpit_complete_vtable_rva'], hex(FINAL_PRIMARY))
        self.assertEqual(proof['vtable_rva'], hex(FINAL_CONTEXT))
        self.assertEqual(proof['slot0_target_rva'], hex(world.CONTEXT_LEAF))
        self.assertEqual(proof['service_sibling_result_writer_state_byte_raw'], 1)
        self.assertIsNone(result['current_world'])
        self.assertFalse(result['actual_writer_execution_verified'])
        self.assertFalse(result['product_eligible'])

    def test_base_phase_and_mixed_vptrs_do_not_reach_service_model(self):
        for primary, context in ((INITIAL_PRIMARY, INITIAL_CONTEXT),
                                 (INITIAL_PRIMARY, FINAL_CONTEXT),
                                 (FINAL_PRIMARY, INITIAL_CONTEXT)):
            with self.subTest(primary=primary, context=context):
                memory = make_memory(primary, context)
                with self.assertRaisesRegex(ValueError, 'fixture_object_vtable_mismatch|cockpit_receiver_and_context_layout_disagrees'):
                    memory.collect()
                self.assertFalse(any(row[3] == memory.leaf for row in memory.requests))


if __name__ == '__main__':
    unittest.main()
