"""Independent focus/preview projection; invented memory, no game or NVDA."""
from copy import deepcopy
import unittest

from elite_access.current_menu_provider import focus_text
from native.current_menu_content import CurrentMenuUnsupported
from native.test_session_panel_semantics import projection_fixture
from native.test_session_preview import PreviewMemory


def fixture(memory, index=0):
    result, reads = memory.collect_proposed(index)
    packet_id = memory.packet_id
    current = projection_fixture(memory, result, reads)
    # This outer envelope is synthetic, while repeated invented-memory packets
    # correctly get distinct IDs. Preserve the late observations' actual IDs.
    current.report['packet_start']['packet_id'] = packet_id
    current.report['packet_end']['packet_id'] = packet_id
    current.details['input_route_gate']['native_packet_id'] = packet_id
    return current


class SessionPreviewContentTests(unittest.TestCase):
    def test_focus_move_and_preview_update_are_separate_current_changes(self):
        memory = PreviewMemory()
        first = fixture(memory).prepare(expected_module_base=memory.module_base)
        moved = fixture(memory, 1).prepare(expected_module_base=memory.module_base)
        memory.set_text(memory.preview_text_d, 'Basic Flight\r')
        chosen = fixture(memory, 1).prepare(expected_module_base=memory.module_base)
        self.assertEqual(first.content.label, 'First session')
        self.assertEqual(moved.content.label, 'Second session')
        self.assertEqual(first.context_texts, (('preview_title', 'Pilot Assessment (Tutorial)\r'),))
        self.assertEqual(moved.context_texts, first.context_texts)
        self.assertEqual(chosen.context_texts, (('preview_title', 'Basic Flight\r'),))
        self.assertEqual(moved.content, chosen.content)
        self.assertEqual(first.context_fingerprint, chosen.context_fingerprint)
        self.assertNotEqual(moved.binding_fingerprint, chosen.binding_fingerprint)
        for prepared in (first, moved, chosen):
            self.assertIsNone(prepared.content.selected)
            self.assertIsNone(prepared.content.enabled)
        self.assertIn('Second session, 현재 표시 2개 중 2, 설명 제목: Pilot Assessment (Tutorial)\n', focus_text(moved))
        self.assertIn('설명 제목: Basic Flight\n', focus_text(chosen))
        self.assertNotIn('선택됨', focus_text(chosen))

    def test_mixed_or_missing_preview_ownership_never_becomes_speech(self):
        memory = PreviewMemory()
        original = fixture(memory)
        mutations = {
            'selected': lambda p: p.update(selected=True),
            'missing_selected': lambda p: p.pop('selected'),
            'product_claim': lambda p: p.update(product_eligible=True),
            'panel_binding': lambda p: p['panel_binding'].update(value='0x8000'),
            'wrong_label_type': lambda p: p['label']['class'].update(qualified_name='other::Label'),
            'row_owner': lambda p: p['binding_qnames'][0]['namespace'].update(owner_slot='0x8000'),
            'wrong_row': lambda p: p['binding_qnames'][1].update(row_address='0x8000'),
            'wrong_namespace': lambda p: p['binding_qnames'][1]['namespace']['uri'].update(text='other'),
            'boolean_namespace_kind': lambda p: p['binding_qnames'][1]['namespace'].update(kind_low4=True),
            'uri_owner': lambda p: p['binding_qnames'][2]['namespace']['uri'].update(owner_slot='0x8000'),
            'missing_qname': lambda p: p['binding_qnames'].pop(),
            'missing_membership': lambda p: p['display_memberships'].pop(),
            'duplicate_membership': lambda p: p['display_memberships'].append(deepcopy(p['display_memberships'][0])),
            'wrong_path': lambda p: p['label_to_root'].pop(),
            'wrong_packet': lambda p: p['title_late_observation'].update(native_packet_id=999),
            'changed_title': lambda p: p.update(title='Unobserved title'),
            'old_title': lambda p: p.update(title_state='pending_late_text'),
        }
        for case, mutate in mutations.items():
            with self.subTest(case=case):
                current = deepcopy(original)
                mutate(current.details['menu']['preview_title'])
                with self.assertRaises(CurrentMenuUnsupported):
                    current.prepare(expected_module_base=memory.module_base)
        current = deepcopy(original)
        current.details['menu'].pop('preview_title')
        with self.assertRaisesRegex(CurrentMenuUnsupported, 'session_preview_missing'):
            current.prepare(expected_module_base=memory.module_base)


if __name__ == '__main__':
    unittest.main()
