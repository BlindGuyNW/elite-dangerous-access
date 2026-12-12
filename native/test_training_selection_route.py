"""Invented current Training selection route using the normal owned-byte fixture."""
from collections import Counter
import struct
import unittest
from unittest.mock import patch

from native import current_training_list_impl as module
from native.as3_catalog import catalog_slots
from native.test_current_training_list_impl import Memory as ListMemory


class Memory(ListMemory):
    def __init__(self):
        super().__init__()
        self.current_catalogs={}
        self.reads=Counter()
        self.on_owned_read=None
        old=self.impl_rows
        self.impl_rows=self.alloc(7*64)
        self.data[self.impl_rows:self.impl_rows+3*64]=self.data[old:old+3*64]
        self.pack(self.impl_traits+0x38,'<2Q',self.impl_rows,7)
        self.base_row=self.row(self.impl_rows,3,'_base',3,0x48,self.private_ns)
        self.pack(self.impl+0x48,'<Q',self.s)
        method_table=self.q(self.impl_traits+0xb8)
        original_values=self.q(method_table+8)
        values=self.alloc(6*32)
        self.data[values:values+96]=self.data[original_values:original_values+96]
        self.pack(method_table+8,'<2Q',values,6)
        old_original=self.q(self.abc+0x90)
        old_runtime=self.q(self.file+0x130)
        bodies,runtime,mapping=self.alloc(48),self.alloc(480),self.alloc(28)
        self.data[bodies:bodies+24]=self.data[old_original:old_original+24]
        self.data[runtime:runtime+240]=self.data[old_runtime:old_runtime+240]
        self.pack(self.abc+0x90,'<3Q',bodies,6,6)
        self.pack(self.abc+0xa8,'<2Q',mapping,7)
        self.pack(self.file+0x130,'<3Q',runtime,6,6)
        self.route_methods={}
        for method in range(1,7):
            self.pack(mapping+4*method,'<I',method-1)
        for ordinal,name,code in ((4,'getSelectedItem','d0302048'),
                                  (5,'getSelectedItems','d0302048'),
                                  (6,'setSelectedIndices','d03047')):
            metadata=self.row(self.impl_rows,ordinal,name,11,ordinal-1,self.public_ns)
            self.route_methods[name]=metadata
            self.pack(values+(ordinal-1)*32,'<I12xIIQ',6,ordinal,0,self.impl_traits)
            record=self.source+0x28+0x500+64*(ordinal-1)
            code=bytes.fromhex(code)
            body=bytes((ordinal,1,2 if ordinal==6 else 1,4,5,len(code)))+code+b'\0\0'
            self.data[record:record+len(body)]=body
            self.pack(bodies+8*(ordinal-1),'<Q',record)
            self.pack(runtime+80*(ordinal-1)+8,'<Q',record+len(body))
        inherited=self.make_traits('fixture::VListInheritedStorage',[
            ('_dataProvider',3,0x1f8),('_visibleItemRenderers',3,0x210)])
        slots=self.q(inherited+0x38)
        self.pack(inherited+0x28,'<2Q',2,self.skin_parent+0x28)
        self.pack(self.skin_t+0x28,'<2Q',4,inherited+0x28)
        self.provider_row=self.row(slots,0,'_dataProvider',3,0x1f8,self.private_ns)
        self.row(slots,1,'_visibleItemRenderers',3,0x210,self.private_ns)
        self.provider_slot=self.s+0x1f8
        self.provider=self.alloc(0x48)
        provider_t=self.make_traits('fixture::TrainingProvider',[])
        self.pack(self.provider_slot,'<Q',self.provider)
        self.pack(self.provider,'<Q',self.base+module.GENERIC_INSTANCE_VTABLE)
        self.pack(self.provider+0x28,'<Q',provider_t)
        vector,data=self.alloc(0x78),self.alloc(2*32)
        self.vector_data=data
        self.pack(self.s+0x210,'<Q',vector)
        self.pack(vector,'<Q',self.base+0x4e02a60)
        self.pack(vector+0x40,'<Q',self.base+0x4e02158)
        self.pack(vector+0x58,'<2Q',data,2)
        traits=self.make_traits('components.itemRenderers::SessionPanelListButton',[('_data',2,0x200)])
        self.data_row=self.q(traits+0x38)
        self.pack(self.data_row+24,'<Q',self.private_ns)
        self.pack(self.data_row+40,'<Q',self.file)
        self.rows=[]
        elements=[]
        for i in range(2):
            s,d,slot=self.alloc(0x230),self.alloc(0x90),self.alloc(8)
            value_address=data+i*32
            self.pack(value_address,'<I12xQ',0xc,s)
            self.pack(s,'<Q',self.base+0x4e15b00)
            self.pack(s+0x28,'<Q',traits)
            self.pack(s+0x88,'<Q',d)
            self.pack(d,'<Q',self.base+0x04def008)
            self.pack(slot,'<Q',d)
            self.pack(s+0x200,'<I12xQ',0xc,self.alloc(0x30))
            item={'as3':s,'owner_slot':value_address+16,'traits':traits,'display':d}
            self.rows.append((item,slot,i))
            elements.append({'index_zero_based':i,'value_address':hex(value_address),'flags':'0xc','as3':hex(s),
                             'display':hex(d),'display_owner_slot':hex(slot),'display_child_index':i})
        self.vector={'address':hex(vector),'owner_slot':hex(self.s+0x210),'data':hex(data),'count':2,
                     'current_display_membership_verified':True,'elements':elements}
        self.refresh_catalogs()

    def q(self, address):
        return struct.unpack_from('<Q', self.data, address)[0]

    def read(self, *request):
        self.reads[request] += 1
        if self.on_owned_read is not None:
            self.on_owned_read(request, self.reads[request])
        return super().read(*request)

    def row(self, table, index, name, kind, offset, namespace):
        a=table+index*64
        self.pack(a,'<QqIiQ',self.string(name),-1,kind<<6,offset,namespace)
        self.pack(a+40,'<Q',self.file)
        return a

    def class_name(self,item):
        if item['as3']==self.s:
            return module.LIST_CLASS
        return 'components.itemRenderers::SessionPanelListButton'

    def refresh_catalogs(self):
        for item in (self.vlist,self.rows[0][0]):
            t=item['traits']
            self.current_catalogs[t]=catalog_slots(self.read,build_id=module.BUILD_ID,instance=item['as3'],
                instance_owner_slot=item['owner_slot'],traits=t,read_values=False)
        self.reads.clear()

    def collect(self):
        # Previous index-storage decoding is a separate contract. This fake
        # supplies only its consumed namespace facts, with no native profile.
        storage = {'getter_result_candidate': 1, 'qnames': {
            'getSelectedIndex': {'namespace': {'address': hex(self.public_ns)}},
            '_selectedIndices': {'namespace': {'address': hex(self.private_ns)}},
        }}
        with patch.object(module, '_selection_storage', return_value=storage):
            return module.read_training_list_impl(self, self.vlist, _visible_rows=(self.rows, self.vector))


class RouteTests(unittest.TestCase):
    def test_full_research_reads_have_actual_owners_and_stay_nonsemantic(self):
        m=Memory()
        result=m.collect()
        route=result['selection_route']
        self.assertIsNone(result['selected'])
        self.assertEqual(result['selection_storage']['getter_result_candidate'],1)
        self.assertTrue(route['base_reference']['equals_current_vlist'])
        self.assertEqual(route['data_provider']['target_class']['qualified_name'],'fixture::TrainingProvider')
        self.assertNotEqual(route['data_provider']['declaring_slot_container'],
                            hex(m.skin_parent+0x28))
        self.assertFalse(route['data_provider']['declaring_class_verified'])
        self.assertEqual({name:record['method']['original_body']['method_id']
                          for name,record in route['selection_methods'].items()},
                         {'getSelectedItem':4,'getSelectedItems':5,'setSelectedIndices':6})
        self.assertEqual([item['visible_index'] for item in route['visible_rows']['rows']],[0,1])
        for item, (source,_,_) in zip(route['visible_rows']['rows'],m.rows):
            key=tuple(item['data']['read_tuple'])
            self.assertEqual(key,(source['as3']+0x200,32,source['owner_slot'],source['as3'],0x220))
            self.assertEqual(m.reads[key],2)
        self.assertLess(result['read_count'],module.MAX_READS)
        self.assertFalse(route['data_provider_item_order_verified'])
        self.assertFalse(route['selection_to_visible_roster_verified'])
        self.assertFalse(route['property_lookup_verified'])
        self.assertFalse(route['product_eligible'])
        self.assertIsNone(route['selected'])
        self.assertFalse(result['native_end_verified'])

    def test_equal_text_namespace_is_not_current_public_method(self):
        m=Memory()
        m.pack(m.route_methods['getSelectedItem']+24,'<Q',m.namespace('',0))
        route=m.collect()['selection_route']
        self.assertEqual(route['selection_methods']['getSelectedItem']['state'],
                         'exact_current_public_binding_unavailable')
        self.assertIsNone(route['selected'])

    def test_foreign_method_declaration_rejects(self):
        m=Memory()
        m.pack(m.route_methods['getSelectedItem']+40,'<Q',m.file+8)
        with self.assertRaisesRegex(ValueError,'row_and_dispatch_file_mismatch'):
            m.collect()

    def test_base_foreign_and_tagged_provider_stay_unbound(self):
        m=Memory()
        m.pack(m.impl+0x48,'<Q',m.provider)
        m.pack(m.provider_slot,'<Q',m.provider|1)
        route=m.collect()['selection_route']
        self.assertFalse(route['base_reference']['equals_current_vlist'])
        self.assertNotIn('target_header_hex',route['data_provider'])
        self.assertIsNone(route['selected'])

    def test_forged_visible_row_alias_rejects(self):
        m=Memory()
        item,slot,index=m.rows[1]
        m.rows[1]=({**item,'owner_slot':m.rows[0][0]['owner_slot']},slot,index)
        with self.assertRaisesRegex(ValueError,'visible_row_identity_disagrees'):
            m.collect()

    def test_duplicate_models_remain_unmapped(self):
        m=Memory()
        first=m.rows[0][0]['as3']
        second=m.rows[1][0]['as3']
        pointer=m.q(first+0x210)
        m.pack(second+0x210,'<Q',pointer)
        route=m.collect()['selection_route']
        self.assertEqual([row['data']['strong_instance_pointer_candidate']
                          for row in route['visible_rows']['rows']],[hex(pointer),hex(pointer)])
        self.assertIsNone(route['selected'])
        self.assertFalse(route['selection_to_visible_roster_verified'])

    def test_late_raw_data_change_and_packet_change_reject(self):
        for mode in ('data','provider','packet'):
            with self.subTest(mode=mode):
                m=Memory()
                s=m.rows[1][0]['as3']
                def change(key,n):
                    if key[0]==(m.provider_slot if mode=='provider' else s+0x200) and n==2:
                        if mode=='data':
                            m.pack(key[0],'<I',0x20c)
                        elif mode=='provider':
                            m.pack(key[0],'<Q',0)
                        else:
                            m.session.packet_id+=1
                m.on_owned_read=change
                with self.assertRaisesRegex(ValueError,'focus_domain_bytes_changed|packet_changed'):
                    m.collect()
                self.assertEqual(m.phase,'discovery')

    def test_visible_vector_count_display_owner_and_ordinal_are_current(self):
        for case in ('count', 'display_owner', 'ordinal'):
            with self.subTest(case=case):
                m = Memory()
                if case == 'count':
                    m.vector['count'] = 1
                elif case == 'display_owner':
                    m.vector['elements'][0]['display_owner_slot'] = '0x90000'
                else:
                    m.vector['elements'][0]['index_zero_based'] = 1
                with self.assertRaisesRegex(ValueError, 'selection_route_'):
                    m.collect()

    def test_foreign_private_base_namespace_leaves_base_unread(self):
        m = Memory()
        m.pack(m.base_row + 24, '<Q', m.namespace('', 3))
        route = m.collect()['selection_route']
        self.assertIsNone(route['base_reference']['equals_current_vlist'])
        self.assertIsNone(route['selected'])
        self.assertFalse(any(request[0] == m.impl + 0x48 for request in m.reads))

    def test_unreviewed_provider_declaration_leaves_field_unread(self):
        m = Memory()
        m.pack(m.provider_row + 40, '<Q', m.file + 8)
        m.refresh_catalogs()
        route = m.collect()['selection_route']
        self.assertEqual(route['data_provider']['state'], 'provider_slot_declaration_unreviewed')
        self.assertNotIn('reference_raw', route['data_provider'])
        self.assertFalse(any(request[0] == m.provider_slot for request in m.reads))
        self.assertFalse(route['product_eligible'])
