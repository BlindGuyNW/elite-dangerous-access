"""Synthetic type-boundary checks for the research-only Home input route."""
from copy import deepcopy
import unittest

from native.as3_catalog import BUILD_ID
from native.current_home_select_predicate import read_current_home_select_predicate
from native.current_input_method_link import (
    LARGE_LEAF_CLASS,
    LEAF_CLASS,
    read_current_input_method_link,
)
from native.current_named_original_method import read_current_named_original_method
from native.focus_manager_current import read_focus_manager_current
from native.test_current_home_select_predicate import PredicateMemory
from native.test_current_named_original_method import SELECTOR


def make_sources(class_name):
    memory = PredicateMemory()
    memory._rename(memory.focus_t, *class_name.split('::'))
    prior = read_focus_manager_current(
        memory.read, build_id=BUILD_ID, module_base=memory.base,
        abc_file=memory.file, file_owner_slot=memory.slot, method=memory.method,
        root=memory.root, root_owner_slot=memory.root_slot, root_class='MainMenuApp',
    )
    scope = memory.inspect(prior)
    named = read_current_named_original_method(
        memory, build_id=BUILD_ID, module_base=memory.base,
        item=scope['current_focus'], expected_class=class_name, selector=SELECTOR,
    )
    return memory, scope, named


def read_link(memory, scope, named):
    return read_current_input_method_link(memory, focus_scope=scope, named_original=named)


def read_predicate(memory, scope, named, link):
    candidate = {
        'root_class': 'MainMenuApp',
        'root': deepcopy(scope['root']),
        'chain': deepcopy(memory.chain),
        'product_eligible': False,
        'target_mask_and_gate_pass': True,
        'details': {'input_route': {'chain': deepcopy(memory.chain)}},
    }
    return read_current_home_select_predicate(
        memory, candidate=candidate, focus_scope=scope,
        named_original=named, input_method_link=link,
    )


class LargeHomeInputTests(unittest.TestCase):
    def test_both_supported_classes_keep_full_route_research_only(self):
        for class_name in (LEAF_CLASS, LARGE_LEAF_CLASS):
            with self.subTest(class_name=class_name):
                memory, scope, named = make_sources(class_name)
                result = read_predicate(memory, scope, named, read_link(memory, scope, named))
                self.assertEqual(scope['current_focus']['class']['qualified_name'], class_name)
                self.assertEqual(result['reverse_button_item']['class']['qualified_name'], class_name)
                self.assertTrue(result['source_bound_selectable_value'])
                self.assertIsNone(result['enabled'])
                self.assertIsNone(result['activation_available'])
                self.assertIsNone(result['method_predicate_result'])
                self.assertFalse(result['actual_invocation_verified'])
                self.assertFalse(result['product_eligible'])
                self.assertEqual(result['state'], 'pending_caller_packet_validation')

    def test_scope_and_named_class_must_match_in_both_directions(self):
        for original, other in (
            (LEAF_CLASS, LARGE_LEAF_CLASS),
            (LARGE_LEAF_CLASS, LEAF_CLASS),
        ):
            with self.subTest(original=original):
                memory, scope, named = make_sources(original)
                named['class']['qualified_name'] = other
                with self.assertRaisesRegex(ValueError, 'current_leaf_or_root_disagrees'):
                    read_link(memory, scope, named)

    def test_fresh_actual_class_change_is_rejected_in_both_directions(self):
        for original, changed in (
            (LEAF_CLASS, LARGE_LEAF_CLASS),
            (LARGE_LEAF_CLASS, LEAF_CLASS),
        ):
            with self.subTest(original=original):
                memory, scope, named = make_sources(original)
                memory._rename(memory.focus_t, *changed.split('::'))
                with self.assertRaisesRegex(ValueError, 'current_leaf_class_changed'):
                    read_link(memory, scope, named)

    def test_generic_button_is_not_an_allowed_type(self):
        memory, scope, named = make_sources(LEAF_CLASS)
        scope['current_focus']['class']['qualified_name'] = 'core.components::Button'
        named['class']['qualified_name'] = 'core.components::Button'
        with self.assertRaisesRegex(ValueError, 'current_leaf_or_root_disagrees'):
            read_link(memory, scope, named)

    def test_large_reverse_reference_to_another_same_type_is_rejected(self):
        memory, scope, named = make_sources(LARGE_LEAF_CLASS)
        link = read_link(memory, scope, named)
        _, other, _ = memory.display_object(LARGE_LEAF_CLASS)
        memory.pack(memory.skin_s + 0xf8, '<Q', other)
        with self.assertRaisesRegex(ValueError, 'reverse_button_mismatch'):
            read_predicate(memory, scope, named, link)


if __name__ == '__main__':
    unittest.main()
