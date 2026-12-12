import unittest,copy
from dataclasses import replace
from native.fixtures.current_focus_runtime_test_fixture import fixture
from native.current_focus_runtime_dependencies import refresh_runtime_dependencies

class Independent(unittest.TestCase):
    def test_returned_counter_mutation_does_not_modify_next(self):
        s,c,cap,peer=fixture();g=cap._partition_guard;expected=g.removals(cap);change=g.removals(cap)
        change[next(iter(change))]+=99
        self.assertEqual(g.removals(cap),expected)
    def test_equal_child_recipe_clone_rejected(self):
        s,c,cap,peer=fixture();r=cap._original;part=r._children[0]
        r._children=(replace(part,recipe=copy.copy(part.recipe)),)+r._children[1:]
        with self.assertRaises(ValueError):cap._require_owner(s,c)
    def test_lost_module_range_fails_before_begin_and_retires(self):
        s,c,cap,peer=fixture();cap._io.modules.pop(next(iter(cap._io.modules)))
        result=refresh_runtime_dependencies(cap,s,c)
        self.assertFalse(result.complete);self.assertEqual(peer.ends,0);self.assertTrue(cap._original._fence.retired)

if __name__=='__main__':unittest.main()
