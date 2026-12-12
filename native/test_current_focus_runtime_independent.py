import unittest
from types import SimpleNamespace
from dataclasses import replace
from native.current_focus_runtime_dependencies import _source_aliases,_protection_delegation,RuntimeDependenciesUnsupported
from native.fixtures.current_focus_runtime_test_fixture import fixture

class Independent(unittest.TestCase):
    def test_owner_intersects_end_of_each_delegated_range(self):
        s,c,cap,peer=fixture();keys=tuple(k for k,_ in cap._source_keys)
        for key in keys:
            alias=(0x310000,8,key[0]+key[1]-1,0x310000,8)
            with self.subTest(key=key),self.assertRaises(RuntimeDependenciesUnsupported):
                _source_aliases(SimpleNamespace(saved={**cap._io.saved,alias:b'x'*8}),keys)
    def test_implicit_vptr_partial_intersection(self):
        s,c,cap,peer=fixture();r=cap._original;obj=r._objects[0]
        r._objects=(replace(obj,address=cap._node[0]-7,fields=((0x100,4),)),)
        with self.assertRaisesRegex(RuntimeDependenciesUnsupported,'protected_role_alias'):
            _protection_delegation(r,cap._field_keys,cap._node,cap._chars)

if __name__=='__main__': unittest.main()
