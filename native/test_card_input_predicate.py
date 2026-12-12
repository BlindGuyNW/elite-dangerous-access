"""Invented-memory boundary tests; not actual card availability acceptance."""
import unittest
from native.current_input_method_link import CARD_LEAF_CLASS, LEAF_CLASS, LARGE_LEAF_CLASS
from native.test_large_home_input import make_sources, read_link, read_predicate


def card_sources():
    memory, scope, named = make_sources(CARD_LEAF_CLASS)
    memory._rename(memory.skin_t, 'skins', 'HMenuGlowButtonSkin')
    return memory, scope, named


class CardInputPredicateTests(unittest.TestCase):
    def test_card_current_chain_keeps_all_semantic_gaps(self):
        for selectable, toggleable in ((0, 0), (1, 0), (1, 1)):
            with self.subTest(selectable=selectable, toggleable=toggleable):
                memory, scope, named = card_sources()
                memory.pack(memory.focus_s+0x160, '<3B', selectable, 1, toggleable)
                result=read_predicate(memory,scope,named,read_link(memory,scope,named))
                self.assertEqual(result['skin_item']['class']['qualified_name'],'skins::HMenuGlowButtonSkin')
                self.assertEqual(result['reverse_button_item']['class']['qualified_name'],CARD_LEAF_CLASS)
                self.assertEqual(result['source_bound_selectable_value'],bool(selectable))
                self.assertEqual(result['conditional_original_endpoint'],
                    ('toggle_at_31' if toggleable else 'select_at_43') if selectable else None)
                for key in ('enabled','activation_available','method_predicate_result'):
                    self.assertIsNone(result[key])
                for key in ('product_eligible','actual_invocation_verified','property_lookup_verified',
                            'branch_endpoint_dispatch_verified','global_focus_verified','modal_order_verified','aba_excluded'):
                    self.assertIs(result[key],False)
                self.assertIs(result['caller_native_end_required'],True)
                self.assertEqual(result['state'],'pending_caller_packet_validation')

    def test_card_rejects_home_skin(self):
        memory,scope,named=make_sources(CARD_LEAF_CLASS)
        with self.assertRaises(ValueError):
            read_predicate(memory,scope,named,read_link(memory,scope,named))

    def test_home_types_reject_card_skin(self):
        for cls in (LEAF_CLASS,LARGE_LEAF_CLASS):
            with self.subTest(cls=cls):
                memory,scope,named=make_sources(cls)
                memory._rename(memory.skin_t,'skins','HMenuGlowButtonSkin')
                with self.assertRaises(ValueError):
                    read_predicate(memory,scope,named,read_link(memory,scope,named))

    def test_card_rejects_same_class_other_reverse_target(self):
        memory,scope,named=card_sources()
        link=read_link(memory,scope,named)
        _,other,_=memory.display_object(CARD_LEAF_CLASS)
        memory.pack(memory.skin_s+0xf8,'<Q',other)
        with self.assertRaisesRegex(ValueError,'reverse_button_mismatch'):
            read_predicate(memory,scope,named,link)

    def test_card_rejects_current_class_change(self):
        memory,scope,named=card_sources()
        memory._rename(memory.focus_t,'components.itemRenderers','HomeButton')
        with self.assertRaisesRegex(ValueError,'current_leaf_class_changed'):
            read_link(memory,scope,named)

    def test_card_still_rejects_non_null_callback(self):
        memory,scope,named=card_sources()
        memory.pack(memory.callback_slot+16,'<Q',memory.focus_s)
        with self.assertRaisesRegex(ValueError,'unsupported_callback_value'):
            read_predicate(memory,scope,named,read_link(memory,scope,named))

    def test_card_still_rejects_changed_original_skin_body(self):
        memory,scope,named=card_sources()
        memory.data[memory.profile_codes[19]]=0x47
        with self.assertRaises(ValueError):
            read_predicate(memory,scope,named,read_link(memory,scope,named))


if __name__=='__main__':unittest.main()
