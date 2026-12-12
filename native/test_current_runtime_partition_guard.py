"""Owned cold fixture; compare old calculations to new strict source snapshot."""
import copy
import struct
import json
import subprocess
import sys
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from native.fixtures.current_focus_runtime_test_fixture import fixture,new_string
from native.current_focus_runtime_dependencies import (_source_aliases,_protection_delegation,_subtract,
    refresh_runtime_dependencies,RuntimeDependenciesUnsupported)
from native.current_runtime_partition_guard import _RuntimePartitionGuard


def reference(cap):
    io=cap._io
    for key,raw in cap._source_keys:
        if io.saved.get(key)!=raw:raise ValueError('source_key')
    _source_aliases(io,tuple(k for k,_ in cap._source_keys))
    if set(k for k,_ in cap._source_keys)!=set(cap._field_keys+(cap._node,cap._chars)):raise ValueError('source_keyset')
    return _protection_delegation(cap._original,cap._field_keys,cap._node,cap._chars)


class PartitionTests(unittest.TestCase):
    def setUp(self):self.s,self.c,self.cap,self.peer=fixture()
    def guard(self):self.cap._partition_guard.require(self.cap)
    def reject(self):
        with self.assertRaises(Exception):self.guard()

    def test_unchanged_values_equal_reference_and_removals_independent(self):
        expected=reference(self.cap);guard=self.cap._partition_guard
        self.guard();actual=guard.removals(self.cap);self.assertEqual(actual,expected)
        actual.clear();self.assertEqual(guard.removals(self.cap),expected)
        self.assertIs(guard._original,self.cap._original)

    def test_current_byte_equal_nested_container_replacement_allowed(self):
        self.cap._io.saved=copy.deepcopy(self.cap._io.saved)
        self.cap._io.modules=copy.deepcopy(self.cap._io.modules)
        self.cap._io.objects=copy.deepcopy(self.cap._io.objects)
        self.guard();self.assertEqual(self.cap._partition_guard.removals(self.cap),reference(self.cap))

    def test_no_recalculation_after_seal_but_existing_owner_checks_remain(self):
        with (patch('native.current_focus_runtime_dependencies._source_aliases',side_effect=AssertionError('must_not_rebuild')),
              patch('native.current_focus_runtime_dependencies._protection_delegation',side_effect=AssertionError('must_not_rebuild'))):
            self.cap._require_owner(self.s,self.c)
            result=_subtract(self.cap._original._protected,self.cap)
            self.assertTrue(result)

    def test_adding_data_or_owner_alias_retains_old_rejection(self):
        for alias in ((self.cap._node[0],8,*self.cap._node[2:]),
                (0x310000,8,self.cap._node[0]+8,0x310000,8),
                (self.cap._field[0],8,0x300000,*self.cap._field[3:])):
            self.s,self.c,self.cap,self.peer=fixture();self.cap._io.saved[alias]=bytes(alias[1])
            with self.assertRaises(Exception):reference(self.cap)
            self.reject()

    def test_key_and_raw_equal_bool_float_bytearray_are_rejected(self):
        for mode in ('floatkey','boolkey','bytearray','dict_subclass','raw_float'):
            self.s,self.c,self.cap,self.peer=fixture();io=self.cap._io
            if mode=='bytearray':io.saved[self.cap._node]=bytearray(io.saved[self.cap._node])
            elif mode=='dict_subclass':
                class Other(dict):pass
                io.saved=Other(io.saved)
            elif mode=='raw_float':
                # A nested object offset replacing int with equal float can
                # compare equal in ordinary dict equality.
                key=next(iter(io.objects));values=io.objects[key];old=next(iter(values))
                io.objects[key]={(float(old[0]),old[1]):values[old]}
            else:
                key=next(iter(io.saved));modified=list(key)
                if mode=='floatkey':modified[0]=float(modified[0])
                else:
                    # Metadata role size is a source primitive, not an enum.
                    role=self.cap._original._base_recipe._roles[2]
                    object.__setattr__(role,'size',True);self.reject();continue
                io.saved={tuple(modified) if k==key else k:v for k,v in io.saved.items()}
            self.reject()

    def test_mutated_nested_object_and_implicit_vptr_frame_rejected(self):
        for mode in ('nested_raw','vptr','fields','expected'):
            self.s,self.c,self.cap,self.peer=fixture();r=self.cap._original;obj=r._objects[0]
            if mode=='nested_raw':
                key=next(iter(r._io.objects));field=next(iter(r._io.objects[key]));r._io.objects[key][field]=b'FAIL'
            else:
                changed=replace(obj,address=self.cap._node[0]) if mode=='vptr' else replace(obj,fields=((0x100,4),)) if mode=='fields' else replace(obj,expected=(b'FAIL',))
                r._objects=(changed,)
            self.reject()

    def test_base_focus_child_roles_and_text_exact_joint_mutations_reject(self):
        for mode in ('focus','childkey','childrole','text','protected','modulebase','modulesize'):
            self.s,self.c,self.cap,self.peer=fixture();r=self.cap._original
            if mode=='focus':
                old=r._base_recipe._roles[0];object.__setattr__(old,'owner_slot',self.cap._node[0])
            elif mode=='childkey':
                p=r._children[0];object.__setattr__(p,'keys',p.keys+((self.cap._node[0],8,*self.cap._node[2:]),))
            elif mode=='childrole':
                role=r._children[0].recipe._roles[0];object.__setattr__(role,'old_request',(self.cap._node[0],8,*role.old_request[2:]))
            elif mode=='text':
                t=r._base_recipe._text_refresh;object.__setattr__(t,'baseline_other_exact_ranges',t.baseline_other_exact_ranges+((self.cap._node[0]+8,self.cap._node[0]+16),))
            elif mode=='protected':r._protected=r._protected+((self.cap._node[0]+8,self.cap._node[0]+16),)
            elif mode=='modulebase':self.s.module_base+=65536
            else:self.s.module_size+=4096
            with self.subTest(mode=mode):self.reject()

    def test_joint_ledger_and_protection_changes_that_old_recomputes_accept_are_rejected(self):
        r=self.cap._original;key=(0x320010,4,0x238800,0x320000,0x90)
        r._io.saved[key]=b'NEW!'
        r._protected=r._protected+((key[0],key[0]+key[1]),(key[2],key[2]+8))
        # Both original functions can recompute this self-consistent changed
        # ledger; the sealed source frame must still reject the source change.
        self.assertTrue(reference(self.cap));self.reject()

    def test_order_source_count_delegated_tuple_and_wrapper_identity_rejected(self):
        for mode in ('order','count','delegated','wrapper'):
            self.s,self.c,self.cap,self.peer=fixture();cap=self.cap
            if mode=='order':cap._io.saved=dict(reversed(tuple(cap._io.saved.items())))
            elif mode=='count':cap._io.count+=1
            elif mode=='delegated':object.__setattr__(cap,'_source_keys',tuple(reversed(cap._source_keys)))
            else:
                other=replace(cap)
                with self.assertRaises(Exception):cap._partition_guard.require(other)
                continue
            with self.subTest(mode=mode):self.reject()

    def test_mutable_dataclass_identity_and_lock_constant_are_not_authority(self):
        role=self.cap._original._children[0].recipe._roles[0]
        same=role
        object.__setattr__(role,'expected',b'changed')
        self.assertIs(role,same);self.reject()
        self.s,self.c,self.cap,self.peer=fixture()
        with patch('native.current_focus_runtime_dependencies.LOCK_RVA',1):self.reject()

    def test_failed_source_cannot_reach_native_and_old_functions_stay_available(self):
        self.cap._io.saved[self.cap._field]=bytes(8)
        result=refresh_runtime_dependencies(self.cap,self.s,self.c)
        self.assertFalse(result.complete);self.assertEqual(self.peer.ends,0)
        self.assertTrue(self.cap._original._fence.retired)
        with self.assertRaises(Exception):reference(self.cap)

    def test_runtime_current_replacement_and_late_checks_unchanged(self):
        new_string(self.peer,self.cap)
        with patch('subprocess.Popen',side_effect=AssertionError('process forbidden')):
            result=refresh_runtime_dependencies(self.cap,self.s,self.c)
        self.assertTrue(result.complete,result.to_record());self.assertEqual(self.peer.ends,1)
        self.assertEqual(result.to_record()['current_runtime_dependencies']['input_method_utf8'],'button')

    def test_original_reference_rejections_preserved_and_stricter_type_frame_explicit(self):
        records=[]
        for mode in ('unchanged','equal_copy','alias','implicit_vptr','focus_owner','child_role','text_extra',
                     'protected_extra','float_key','bytearray','order','joint_change'):
            self.s,self.c,self.cap,self.peer=fixture();r=self.cap._original
            if mode=='equal_copy':r._io.saved=copy.deepcopy(r._io.saved)
            elif mode=='alias':r._io.saved[(self.cap._node[0],8,*self.cap._node[2:])]=bytes(8)
            elif mode=='implicit_vptr':r._objects=(replace(r._objects[0],address=self.cap._node[0]),)
            elif mode=='focus_owner':object.__setattr__(r._base_recipe._roles[0],'owner_slot',self.cap._node[0])
            elif mode=='child_role':
                role=r._children[0].recipe._roles[0];object.__setattr__(role,'old_request',(self.cap._node[0],8,*role.old_request[2:]))
            elif mode=='text_extra':
                t=r._base_recipe._text_refresh;object.__setattr__(t,'baseline_other_exact_ranges',t.baseline_other_exact_ranges+((self.cap._node[0],self.cap._node[0]+8),))
            elif mode=='protected_extra':r._protected+=((self.cap._node[0],self.cap._node[0]+8),)
            elif mode=='float_key':
                key=next(iter(r._io.saved));other=(float(key[0]),*key[1:]);r._io.saved={other if k==key else k:v for k,v in r._io.saved.items()}
            elif mode=='bytearray':r._io.saved[self.cap._node]=bytearray(r._io.saved[self.cap._node])
            elif mode=='order':r._io.saved=dict(reversed(tuple(r._io.saved.items())))
            elif mode=='joint_change':
                key=(0x320010,4,0x238800,0x320000,0x90);r._io.saved[key]=b'NEW!'
                r._protected+=((key[0],key[0]+key[1]),(key[2],key[2]+8))
            try:reference(self.cap);old=True
            except Exception:old=False
            try:self.guard();new=True
            except Exception:new=False
            records.append({'case':mode,'original_calculation_accepts':old,'sealed_guard_accepts':new})
            with self.subTest(mode=mode):
                self.assertFalse(not old and new,'old rejection must never become new acceptance')
                self.assertEqual(new,mode in ('unchanged','equal_copy'))


if __name__=='__main__':unittest.main()
