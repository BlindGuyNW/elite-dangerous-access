"""Synthetic SessionPanel preview; no live process, input or NVDA."""
import struct
import unittest
import native.test_session_panel_semantics as prior
from native.current_menu_probe import number

from native import session_panel_semantics as proposal

class PreviewMemory(prior.SessionPanelMemory):
    def __init__(self):
        super().__init__()
        self.panel_traits2 = number(self.panel_info['traits'])
        self.preview_buffer = self.set_text(self.preview_text_d, 'Pilot Assessment (Tutorial)\r')

    def collect_proposed(self, index=0):
        return self.collect(index)


class PreviewTests(unittest.TestCase):
    def test_focus_and_title_can_change_independently(self):
        m=PreviewMemory()
        for i,title in ((0,'Pilot Assessment (Tutorial)\r'),(1,'Pilot Assessment (Tutorial)\r'),(1,'Basic Flight\r')):
            m.set_text(m.preview_text_d,title);result,reads=m.collect_proposed(i);preview=result['preview_title']
            self.assertIsNone(preview['title']);self.assertIsNone(preview['selected'])
            prior.finish_texts(m,reads)
            self.assertEqual(preview['title'],title);self.assertEqual(result['focused_index_zero_based'],i)
            self.assertEqual(preview['title_source']['named_path'][0]['instance']['as3'],m.preview_skin['as3'])
            self.assertEqual(preview['panel_binding']['value'],m.preview_label['as3'])
            self.assertFalse(preview['product_eligible'])
    def test_wrong_classes_and_missing_binding_fail_closed(self):
        for case in ('label_class','skin_class','missing'):
            with self.subTest(case=case):
                m=PreviewMemory()
                if case=='label_class':m.set_traits(m.preview_label,m.make_traits('forged::Label',[('_skin',3,0x258)]))
                if case=='skin_class':m.set_traits(m.preview_skin,m.make_traits('forged::TextAreaSkin',[('textField',3,0x240)]))
                if case=='missing':m.pack(number(m.panel_info['as3'])+0x290,'<Q',0)
                with self.assertRaises((ValueError,RuntimeError)):m.collect_proposed()
    def test_single_binding_namespace_kind_and_uri_forgery_rejected(self):
        for owner, field_index, mode in (('panel',1,'kind'),('panel',1,'uri'),
                                         ('label',0,'kind'),('label',0,'uri'),
                                         ('skin',0,'kind'),('skin',0,'uri')):
            with self.subTest(owner=owner,mode=mode):
                m=PreviewMemory()
                traits={'panel':m.panel_traits2,'label':number(m.preview_label['traits']),
                        'skin':number(m.preview_skin['traits'])}[owner]
                rows=struct.unpack_from('<Q',m.data,traits+0x38)[0]
                ns=struct.unpack_from('<Q',m.data,rows+field_index*64+24)[0]
                if mode=='kind':
                    m.pack(ns+0x28,'<B',7)
                else:
                    m.pack(ns+0x38,'<Q',m.string('forged.namespace'))
                with self.assertRaisesRegex(ValueError,'namespace_mismatch|string_mismatch'):
                    m.collect_proposed()

    def test_duplicate_same_name_different_namespace_rejected(self):
        m=PreviewMemory();traits=m.panel_traits2
        old=struct.unpack_from('<Q',m.data,traits+0x38)[0]
        rows=m.alloc(3*64);m.data[rows:rows+128]=m.data[old:old+128]
        m.data[rows+128:rows+192]=m.data[old+64:old+128]
        m.pack(rows+128+24,'<Q',m.alloc(0x40))
        m.pack(traits+0x38,'<2Q',rows,3)
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            m.collect_proposed()

    def test_other_panel_and_display_membership_rejected(self):
        for case in ('other_panel','missing_membership'):
            with self.subTest(case=case):
                m=PreviewMemory()
                if case=='other_panel':
                    other=m.node();m.set_children(m.inner_d,[m.panel_d,other]);m.set_children(other,[m.preview_label_d])
                else:m.set_children(m.panel_d,[m.menu_d])
                with self.assertRaises((ValueError,RuntimeError)):m.collect_proposed()
    def test_pre_recheck_changed_owner_rejected(self):
        m=PreviewMemory();result,reads=m.collect_proposed();m.pack(number(m.panel_info['as3'])+0x290,'<Q',number(m.rows[0]['as3']))
        with self.assertRaises((ValueError,RuntimeError)):prior.finish_texts(m,reads)
        self.assertIsNone(result['preview_title']['title'])
    def test_late_body_changed_during_recheck_rejected(self):
        m=PreviewMemory();result,reads=m.collect_proposed();reads.recheck()
        for packet,item,row,field in reads.pending_late_texts:
            if row is not result['preview_title']:
                late=prior.read_late_text(packet,item,io=reads);row[field]=late['text'];row[field+'_state']='observed_text_pending_native_end';continue
            buffer=m.preview_buffer;count=0
            def change(address,size,seen):
                nonlocal count
                if address==buffer:
                    count+=1
                    if count==2:m.data[buffer] ^= 1
            m.on_read=change
            with self.assertRaises((ValueError,RuntimeError)):prior.read_late_text(packet,item,io=reads)
            self.assertIsNone(row['title'])
            return
        self.fail('preview late read missing')

if __name__=='__main__':unittest.main()
