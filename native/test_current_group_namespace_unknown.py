import unittest
from native import current_group_expansion as group
from native.test_current_group_expansion import Model

class UnknownNamespaceTests(unittest.TestCase):
    def test_null_slot_rechecks_and_remains_unknown(self):
        m = Model()
        m.pack(m.nscache + 154*8, "<Q", 0)
        with self.assertRaises(group.NamespaceSetNotMaterialized):
            m.collect()
        self.assertIsNone(m.focus["expanded"])
        slot = m.nscache + 154*8
        self.assertGreaterEqual(sum(x[0] == slot for x in m.calls), 2)

    def test_bad_pointer_is_not_unknown(self):
        m = Model()
        m.pack(m.nscache + 154*8, "<Q", 1)
        with self.assertRaises(ValueError) as cm:
            m.collect()
        self.assertNotIsInstance(cm.exception, group.NamespaceSetNotMaterialized)

    def test_null_slot_changed_during_recheck_rejected(self):
        m = Model()
        slot = m.nscache + 154*8
        m.pack(slot, "<Q", 0)
        original = m.io.read
        count = [0]
        def read(*key):
            if key[0] == slot:
                count[0] += 1
                if count[0] == 2:
                    m.pack(slot, "<Q", m.nsset)
            return original(*key)
        m.io.read = read
        with self.assertRaises(ValueError) as cm:
            m.collect()
        self.assertNotIsInstance(cm.exception, group.NamespaceSetNotMaterialized)

if __name__ == "__main__":
    unittest.main()
