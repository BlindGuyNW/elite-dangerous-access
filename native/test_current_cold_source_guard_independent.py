import unittest
from native.fixtures.current_focus_children_test_fixture import whole_fixture
from native.current_cold_source_guard import _freeze,_same

class Independent(unittest.TestCase):
    def test_live_nested_object_dict_edit_then_restore(self):
        s,c,r=whole_fixture(); outer=r._io.objects; inner=next(iter(outer.values())); key=next(iter(inner)); raw=inner[key]
        inner[key]=bytes([raw[0]^1])+raw[1:]
        with self.assertRaises(ValueError):r._require_owner(s,c)
        inner[key]=raw
        r._require_owner(s,c)
    def test_equal_shallow_copy_cannot_hide_nested_wrong_type(self):
        saved={'group':{'count':1,'raw':b'x'}}; snap=_freeze(saved)
        changed=saved.copy(); changed['group']=saved['group'].copy();changed['group']['count']=True
        self.assertFalse(_same(changed,snap))
        changed['group']['count']=1; changed['group']['raw']=bytearray(b'x')
        self.assertFalse(_same(changed,snap))
    def test_replaced_session_rejected_even_when_fields_identical(self):
        from copy import copy
        s,c,r=whole_fixture();r._io.session=copy(s)
        with self.assertRaises(ValueError):r._require_owner(r._io.session,c)

if __name__=='__main__':unittest.main()
