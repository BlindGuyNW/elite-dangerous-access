"""Independent world-service malformed source boundaries."""
import unittest
from native.test_current_world_result import Memory


class Independent(unittest.TestCase):
    def test_writer_noncanonical_state_rejected(self):
        f=Memory();f.pack(f.interface+16,'<B',2)
        with self.assertRaisesRegex(ValueError,'writer_layout_disagrees'): f.collect()
    def test_producer_code_mutation_rejected_before_sparse(self):
        f=Memory();rva=f.pool_code[0][0];f.modules[rva]=bytes(len(f.modules[rva]))
        with self.assertRaisesRegex(ValueError,'pool_code_changed'):f.collect()
        self.assertNotIn(f.entry,[x[0] for x in f.requests])
    def test_ambiguous_current_key_does_not_read_sparse(self):
        f=Memory();f.pack(f.dense+16,'<I',f.key)
        b=f.collect()['context_boundary']
        self.assertEqual(b['state'],'service_sibling_dense_index_ambiguous_or_outside')
        self.assertNotIn(f.entry,[x[0] for x in f.requests])
