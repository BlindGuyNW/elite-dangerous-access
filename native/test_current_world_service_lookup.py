"""Read-only R4 fixture. Current lookup code is the exact archived disk body."""
import struct
import unittest
from unittest.mock import patch

from native import current_world_activity as world
from native import test_current_world_activity as original
BODY = bytes.fromhex('69c201100000448bc24c8bc98bd0c1ea1633d06bc2118bd0c1ea0933d069c2010400008bd0c1ea0233d069c28100000033d28bc848c1e80c4833c149f77128498b4120488d0cd0488b04d0483bc1740e443b4008740b488b00483bc175f233c0c34885c074f8488b4010c3')


class Memory(original.Memory):
    def __init__(self):
        super().__init__()
        self.service_route(target=world.CONTEXT_RESULT_SLOT20)
        self.returned = self.alloc(0x140)
        self.lookup = self.alloc(0x30)
        self.buckets = self.alloc(7*8)
        self.sentinel = self.buckets+8
        self.before = self.alloc(24)
        self.match = self.alloc(24)
        self.service = self.alloc(8)
        self.service_vt, self.service_slot18 = 0x4ddf600, 0x200000
        self.pack(self.context+8,'<Q',self.returned)
        self.pack(self.returned,'<Q',self.module_base+world.CONTEXT_RESULT_TABLE)
        self.pack(self.returned+0x138,'<Q',self.lookup)
        self.pack(self.lookup,'<Q',self.module_base+world.LOOKUP_TABLE)
        self.pack(self.lookup+0x20,'<2Q',self.buckets,7)
        self.pack(self.sentinel,'<Q',self.before)
        self.pack(self.before,'<QI4xQ',self.match,0x66e,0)
        self.pack(self.match,'<QI4xQ',self.sentinel,1,self.service)
        self.pack(self.service,'<Q',self.module_base+self.service_vt)
        self.modules[world.CONTEXT_RESULT_TABLE+0x20]=struct.pack('<Q',self.module_base+world.CONTEXT_RESULT_SLOT20)
        self.modules[world.CONTEXT_RESULT_SLOT20]=world.CONTEXT_RESULT_SLOT20_CODE+b'\xcc'*16
        self.modules[world.LOOKUP_TABLE]=struct.pack('<Q',self.module_base+world.LOOKUP_SLOT0)
        self.modules[world.LOOKUP_SLOT0]=BODY
        self.modules[world.SERVICE_PROVIDER_KEY]=struct.pack('<I',1)
        self.modules[world.SETTER_LOOKUP_KEY]=struct.pack('<I',0x66e)
        self.modules[self.service_vt+0x18]=struct.pack('<Q',self.module_base+self.service_slot18)
        self.modules[self.service_slot18]=b'\xcc'*24

    def module_read(self,rva,size):
        if rva==world.LOOKUP_SLOT0 and size==24:
            self.command_id+=1
            return self.modules[rva][:24]
        return super().module_read(rva,size)


class LookupTests(unittest.TestCase):
    def test_current_owned_chain_reads_only_provider_key_then_slot18(self):
        m=Memory()
        result=m.collect()
        b=result['context_boundary']
        self.assertEqual(b['state'],'service_lookup_result_slot18_requires_review')
        self.assertEqual(b['service_lookup_key'],1)
        self.assertEqual(b['later_subobject_lookup_key'],0x66e)
        self.assertEqual(b['service_lookup_bucket_index'],1)
        self.assertEqual(b['service_lookup_model_result'],hex(m.service))
        self.assertEqual(b['service_lookup_result_slot18_target_rva'],hex(m.service_slot18))
        for command in ((m.sentinel,8,m.lookup+0x20,m.buckets,56),
                        (m.before,12,m.sentinel,m.before,24),
                        (m.match,12,m.before,m.match,24),
                        (m.match+16,8,m.before,m.match,24),
                        (m.service,8,m.match+16,m.service,8)):
            self.assertEqual(m.requests.count(command),2)
        self.assertNotIn(m.before+16,[row[0] for row in m.requests])
        self.assertFalse(b['actual_service_resolution_observed'])
        self.assertFalse(b['service_lookup_method_executed'])
        self.assertTrue(result['caller_native_end_required'])
        self.assertIsNone(result['current_world'])
        self.assertFalse(result['product_eligible'])

    def test_body_change_after_observed_24_bytes_stops_before_lookup_heap(self):
        m=Memory()
        m.modules[world.LOOKUP_SLOT0]=BODY[:24]+bytes([BODY[24]^1])+BODY[25:]
        with self.assertRaisesRegex(ValueError,'reviewed_lookup_slot0_instruction_changed'):
            m.collect()
        self.assertNotIn(m.lookup+0x20,[row[0] for row in m.requests])

    def test_count_keys_and_empty_sentinel_have_explicit_boundaries(self):
        for mode,state in (('count','service_lookup_bucket_count_outside_review'),
                           ('key','service_lookup_key_pair_unreviewed'),
                           ('empty','service_lookup_key_absent_in_observed_bucket'),
                           ('zero','service_lookup_matching_result_null'),
                           ('bounded','service_lookup_chain_bound')):
            with self.subTest(mode=mode), patch.object(world,'MAX_LOOKUP_CHAIN',1 if mode=='bounded' else 16):
                m=Memory()
                if mode=='count':
                    m.pack(m.lookup+0x28,'<Q',4097)
                elif mode=='key':
                    m.modules[world.SERVICE_PROVIDER_KEY]=struct.pack('<I',0x66e)
                elif mode=='empty':
                    m.pack(m.sentinel,'<Q',m.sentinel)
                elif mode=='zero':
                    m.pack(m.match+16,'<Q',0)
                b=m.collect()['context_boundary']
                self.assertEqual(b['state'],state)
                self.assertNotIn(m.service,[row[0] for row in m.requests])

    def test_invalid_next_cycle_alias_and_late_owner_mutation_reject(self):
        for mode,error in (('cycle','node_cycle_or_alias'),('alias','result_alias'),
                           ('bucket_alias','bucket_array_invalid'),
                           ('late','dependency_changed'),('owner','owner_anchor_mismatch'),
                           ('packet','native_packet_changed')):
            with self.subTest(mode=mode):
                m=Memory()
                if mode=='cycle':
                    m.pack(m.before,'<Q',m.before)
                elif mode=='alias':
                    m.pack(m.match+16,'<Q',m.lookup+8)
                elif mode=='bucket_alias':
                    m.pack(m.lookup+0x20,'<Q',m.lookup+0x20)
                else:
                    def change(address,size,count):
                        if mode=='late' and address==m.match+16 and count==2:
                            m.pack(m.match+16,'<Q',m.lookup)
                        elif mode=='owner' and address==m.match and count==1:
                            m.pack(m.before,'<Q',m.sentinel)
                        elif mode=='packet' and address==m.match and count==1:
                            m.packet_id+=1
                    m.on_read=change
                with self.assertRaisesRegex(ValueError,error):
                    m.collect()

    def test_foreign_slot18_is_not_called_or_read(self):
        m=Memory()
        m.modules[m.service_vt+0x18]=struct.pack('<Q',0)
        b=m.collect()['context_boundary']
        self.assertEqual(b['state'],'service_lookup_result_slot18_outside_reviewed_text')
        self.assertIsNone(b['service_lookup_result_slot18_target_rva'])
        self.assertNotIn('service_lookup_result_slot18_prefix_hex',b)


if __name__=='__main__':
    suite=unittest.defaultTestLoader.loadTestsFromNames(['__main__','native.test_current_world_activity',
                                                       'native.test_activity_lifecycle'])
    result=unittest.TextTestRunner().run(suite)
    raise SystemExit(not result.wasSuccessful())
