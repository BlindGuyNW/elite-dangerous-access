import copy
import unittest
from types import SimpleNamespace
from native import registered_ui_probe as probe

class JoinShapeTests(unittest.TestCase):
    def fixture(self):
        identity = {'as3':'0x20000', 'owner_slot':'0x22000', 'traits':'0x24000', 'display':'0x26000'}
        cls = {'qualified_name':'core.components::HomeButton'}
        current = {**identity, 'class':copy.deepcopy(cls)}
        original = {'item':copy.deepcopy(identity), 'class':copy.deepcopy(cls),
                    'native_packet_id':1, 'build_id':probe.BUILD_ID}
        predicate = {'native_packet_id':1, 'build_id':probe.BUILD_ID, 'focus_item':copy.deepcopy(identity),
                     'reverse_button_item':{**identity, 'owner_slot':'0x88000', 'class':copy.deepcopy(cls)},
                     'source_bound_selectable_value':True}
        enabled = {'native_packet_id':1, 'build_id':probe.BUILD_ID, 'focus_item':copy.deepcopy(current),
                   'local_enabled_evidence':{'local_enabled':True}, 'state_signal':{'state':'observed'}}
        details = {'focus_input_scope':{'current_focus':current}, 'focus_original_methods':original,
                   'enabled_contract':enabled, 'home_select_predicate':predicate}
        return SimpleNamespace(session=SimpleNamespace(packet_id=1,build_id=probe.BUILD_ID)), {'details':details}

    def test_actual_metadata_shape(self):
        io,candidate=self.fixture()
        probe.attach_ui_enabled_research_join(io,candidate)
        result=candidate['details']['ui_enabled_research']
        self.assertIsNone(result['enabled']); self.assertFalse(result['product_eligible'])
        self.assertTrue(result['caller_native_end_required'])

    def test_foreign_identity_class_and_packet_rejected(self):
        for case in ('item','owner','original_class','reverse_class','enabled_class','packet','bool_packet','build'):
            io,candidate=self.fixture(); d=candidate['details']; o=d['focus_original_methods']
            if case=='item': o['item']['as3']='0x90000'
            elif case=='owner': o['item']['owner_slot']='0x90000'
            elif case=='original_class': o['class']['qualified_name']='foreign'
            elif case=='reverse_class': d['home_select_predicate']['reverse_button_item']['class']['qualified_name']='foreign'
            elif case=='enabled_class': d['enabled_contract']['focus_item']['class']['qualified_name']='foreign'
            elif case=='packet': o['native_packet_id']=2
            elif case=='bool_packet': o['native_packet_id']=True
            else: o['build_id']='foreign'
            with self.subTest(case=case),self.assertRaises(ValueError):
                probe.attach_ui_enabled_research_join(io,candidate)
            self.assertNotIn('ui_enabled_research',d)

if __name__ == '__main__': unittest.main(verbosity=2)
