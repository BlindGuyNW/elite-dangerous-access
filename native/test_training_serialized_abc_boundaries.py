"""Independent serialized ABC ownership and late mutation checks."""
import unittest
from native.test_training_serialized_abc import SourceFixture


class Independent(unittest.TestCase):
    def test_each_length_change_fails_final_recheck(self):
        for which in ('abc', 'source'):
            with self.subTest(which=which):
                f=SourceFixture(); f.collect()
                address=f.m.abc+0x10 if which=='abc' else f.m.source+0x18
                f.m.pack(address,'<I',503005)
                with self.assertRaisesRegex(ValueError,'bytes_changed'):
                    f.view.finish()

    def test_cross_packet_original_owner_receipt_rejected(self):
        f=SourceFixture();f.method['original_file']['file_owner_slot']='0x1234'
        with self.assertRaisesRegex(ValueError,'original_source_disagrees'):
            f.collect()
        self.assertEqual(f.bulk_keys(),[])

    def test_version_corruption_rejected(self):
        f=SourceFixture();f.m.data[f.start]^=1
        with self.assertRaisesRegex(ValueError,'bytes_changed'):
            f.collect()
