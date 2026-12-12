"""Synthetic owned bytes only; target headers intentionally have unknown types."""
import copy
import math
import struct
import unittest
from unittest.mock import patch

from elite_access.native_client import NativeReadError
from native import focus_manager_domain
from native.current_object_fields import read_current_object_fields
from native.current_object_reference_headers import read_current_object_reference_headers, PREFIX_SIZE
from native.test_current_object_fields import FieldMemory


class HeaderMemory(FieldMemory):
    def __init__(self, count=3):
        super().__init__([(f'reference{i}', 3, 0x280+i*16) for i in range(count)])
        self.targets = []
        for index in range(count):
            p = self.alloc(PREFIX_SIZE)
            # Qword0 may be zero, an address outside the module, or an image
            # candidate. None authorizes interpreting the target as a class.
            first = (0, 0x9000, self.module_base+0x123456)[index % 3]
            self.pack(p, '<Q', first)
            self.pack(p+0x28, '<Q', 0xffffffffffffffff-index)
            self.pack(p+0x80, '<Q', 0xdeadbeef+index)
            self.pack(self.instance_address+0x280+index*16, '<Q', p)
            self.targets.append(p)
        self.current_packet, self.current_item = self.packet()
        self.current_packet.io.phase = 'reference_header_diagnostics'

    def gather_headers(self, names=None, **kwargs):
        return read_current_object_reference_headers(self.current_packet, self.current_item,
            [name for name, *_ in self.field_defs] if names is None else names, **kwargs)


class CurrentReferenceHeaderTests(unittest.TestCase):
    def test_actual_field_owners_retain_untyped_prefixes(self):
        m = HeaderMemory(); r = m.gather_headers()
        self.assertEqual(len(r['headers']), 3)
        for index, (name, _, offset) in enumerate(m.field_defs):
            h, p = r['headers'][name], m.targets[index]
            self.assertEqual(h['prefix_hex'], bytes(m.data[p:p+PREFIX_SIZE]).hex())
            self.assertEqual(h['read_tuple'], {'address':hex(p),'size':160,
                'owner_slot':hex(m.instance_address+offset),'expected_owner':hex(p),'span':160})
            request = (p,160,m.instance_address+offset,p,160)
            self.assertGreaterEqual(m.requests.count(request), 2)
            self.assertIsNone(h['qualified_class_name']); self.assertIsNone(h['target_semantics'])
            for key in ('vtable_module_membership_verified','vtable_interpretation_verified',
                        'traits_interpretation_verified','traits_target_followed',
                        'display_interpretation_verified','array_interpretation_verified'):
                self.assertIs(h[key], False)
        self.assertIsNone(r['headers']['reference0']['vtable_rva_candidate'])
        self.assertEqual(r['headers']['reference2']['vtable_rva_candidate'], '0x123456')
        self.assertTrue(r['pending']); self.assertFalse(r['complete'])
        self.assertTrue(r['all_helper_callback_dependencies_rechecked'])
        self.assertLessEqual(r['read_count'],2000)
        for key in ('caller_uncached_recheck_required','caller_current_owner_recheck_required',
                    'caller_native_end_required','caller_coordinator_recheck_required'):
            self.assertIs(r[key], True)
        for key in ('property_lookup_verified','product_eligible','global_focus_verified',
                    'modal_order_verified','atomic_snapshot','aba_excluded'):
            self.assertIs(r[key],False)

    def test_same_target_from_two_actual_fields_keeps_both_owner_anchors(self):
        m=HeaderMemory(2); m.pack(m.instance_address+0x290,'<Q',m.targets[0])
        r=m.gather_headers(); self.assertEqual(r['headers']['reference0']['reference'],r['headers']['reference1']['reference'])
        for offset in (0x280,0x290):
            self.assertGreaterEqual(m.requests.count((m.targets[0],160,m.instance_address+offset,m.targets[0],160)),2)

    def test_one_and_four_names_are_supported_not_five(self):
        for count in (1,4): self.assertEqual(len(HeaderMemory(count).gather_headers()['headers']),count)
        m=HeaderMemory(5); before=len(m.requests)
        with self.assertRaisesRegex(ValueError,'names_invalid'): m.gather_headers()
        self.assertEqual(len(m.requests),before)

    def test_names_and_item_identity_are_validated_before_read(self):
        for names in ([],['reference0','reference0'],'reference0',[None],[''],['a\0b'],['a'*257]):
            m=HeaderMemory(); before=len(m.requests)
            with self.subTest(names=names), self.assertRaises(ValueError): m.gather_headers(names)
            self.assertEqual(len(m.requests),before)
        for key in ('as3','owner_slot','traits','display'):
            m=HeaderMemory(); bad=copy.deepcopy(m.current_item); bad[key]+=8;before=len(m.requests)
            with self.subTest(key=key),self.assertRaises(ValueError):
                read_current_object_reference_headers(m.current_packet,bad,['reference0'])
            self.assertEqual(len(m.requests),before)

    def test_null_tags_noncanonical_and_misaligned_targets_are_not_read(self):
        for reference in (0,1,2,3,0x1234,2**47,2**64-8):
            m=HeaderMemory(1);m.pack(m.instance_address+0x280,'<Q',reference)
            with self.subTest(reference=reference),self.assertRaises(ValueError):m.gather_headers()
            self.assertFalse(any(a==reference and size==160 for a,size,*_ in m.requests))

    def test_nonreference_slot_cannot_authorize_target_prefix(self):
        for kind in (2,5,6,7,8):
            m=HeaderMemory(1);m.pack(m.rows+16,'<I',kind<<6)
            with self.subTest(kind=kind),self.assertRaises(ValueError):m.gather_headers()
            self.assertFalse(any(a==m.targets[0] for a,*_ in m.requests))

    def test_duplicate_current_field_names_are_rejected(self):
        m=HeaderMemory(2);first=struct.unpack_from('<Q',m.data,m.rows)[0];m.pack(m.rows+64,'<Q',first)
        with self.assertRaisesRegex(ValueError,'ambiguous'):m.gather_headers(['reference0'])

    def test_old_packet_catalog_is_not_reused_after_row_change(self):
        m=HeaderMemory(1);read_current_object_fields(m.current_packet,m.current_item,['reference0'])
        m.pack(m.rows+16,'<I',8<<6)
        with self.assertRaises(ValueError):m.gather_headers()

    def test_actual_owner_traits_display_bridge_changes_are_rejected(self):
        for mode in ('owner','traits','display','bridge'):
            m=HeaderMemory(1)
            if mode=='owner':m.pack(m.owner_slot,'<Q',0)
            if mode=='traits':m.pack(m.instance_address+0x28,'<Q',m.traits)
            if mode=='display':m.pack(m.instance_address+0x88,'<Q',m.root)
            if mode=='bridge':m.pack(m.field_display+0x140+24,'<Q',m.root)
            with self.subTest(mode=mode),self.assertRaises((ValueError,NativeReadError)):m.gather_headers()

    def test_wrapper_change_between_field_and_target_read_is_rejected(self):
        m=HeaderMemory(1)
        def change(address,size,count):
            if address==m.targets[0] and size==160:m.pack(m.instance_address+0x280,'<Q',0)
        m.on_read=change
        with self.assertRaisesRegex(NativeReadError,'owner_anchor'):m.gather_headers()

    def test_row_wrapper_prefix_and_parent_change_before_final_compare_is_rejected(self):
        for mode in ('row','wrapper','prefix','parent'):
            m=HeaderMemory(1);changed=False
            def change(address,size,count):
                nonlocal changed
                if address==m.targets[0] and size==160 and count==2 and not changed:
                    changed=True
                    if mode=='row':m.pack(m.rows+20,'<I',0x290)
                    if mode=='wrapper':m.pack(m.instance_address+0x280,'<Q',0)
                    if mode=='prefix':m.data[m.targets[0]+0x9f]^=1
                    if mode=='parent':m.pack(m.owner_slot,'<Q',0)
            m.on_read=change
            with self.subTest(mode=mode),self.assertRaises((ValueError,NativeReadError)):m.gather_headers()

    def test_short_prefix_and_budget_are_rejected(self):
        m=HeaderMemory(1);original=m.read
        def short(address,size,*owner):
            raw=original(address,size,*owner)
            return raw[:-1] if address==m.targets[0] and size==160 else raw
        with patch.object(m,'read',side_effect=short),self.assertRaisesRegex(ValueError,'short_read'):m.gather_headers()
        for args in ({'max_reads':1},{'max_reads':2001},{'max_reads':True},{'max_seconds':4},{'max_seconds':math.nan}):
            with self.subTest(args=args),self.assertRaises(ValueError):HeaderMemory(1).gather_headers(**args)

    def test_last_read_late_completion_and_discovery_cache_are_rejected(self):
        total=HeaderMemory(1).gather_headers()['read_count'];m=HeaderMemory(1);tick=[0.];calls=[0];original=m.read
        def late(*args):
            raw=original(*args);calls[0]+=1
            if calls[0]==total:tick[0]=2.
            return raw
        with patch.object(m,'read',side_effect=late),patch.object(focus_manager_domain.time,'monotonic',side_effect=lambda:tick[0]):
            with self.assertRaisesRegex(ValueError,'deadline'):m.gather_headers(max_seconds=1)
        self.assertEqual(calls[0],total)
        m=HeaderMemory(1);m.current_packet.io.phase='discovery'
        with self.assertRaisesRegex(ValueError,'uncached_callback'):m.gather_headers()

    def test_native_end_failure_cannot_accept_pending_headers(self):
        m=HeaderMemory(1);r=m.gather_headers();accepted=None
        m.current_packet.io.recheck();m.end_failure=True
        with self.assertRaises(NativeReadError):
            m.end();accepted=r
        self.assertIsNone(accepted);self.assertTrue(r['pending']);self.assertFalse(r['complete'])


if __name__=='__main__':
    unittest.main()
