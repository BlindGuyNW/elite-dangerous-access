"""Run the Credits wire through the registered fixture and actual graph code."""
import struct
import unittest
from unittest.mock import patch

from native.current_menu_probe import Limits
from native.test_registered_dialog_text import RegisteredDialogMemory


class CreditsMemory(RegisteredDialogMemory):
    def __init__(self):
        super().__init__()
        root_traits = self.make_traits('CreditsApp', [('tfContainer', 3, 0x1d0)])
        self.app = self.attach(self.root, root_traits)
        self.container = self.node()
        # A built-in Traits table need not pass the custom class classifier.
        builtin_traits = self.make_traits('BuiltInFixture', [])
        self.pack(builtin_traits, '<Q', self.module_base + 0x04e15bf0)
        self.link(self.app, 0x1d0, self.attach(self.container, builtin_traits))
        self.set_children(self.root, [self.container])
        self.branch = self.node()
        self.leaf = self.node(kind='text')
        self.attach(self.leaf, builtin_traits, text=True)
        self.body_text_bytes = self.set_text(self.leaf, 'Fixture Credits')
        self.set_children(self.container, [self.branch])
        self.set_children(self.branch, [self.leaf])

    def read_credits(self):
        return self.capture_registered(root_metadata=True, root_metadata_path=('tfContainer',),
                                       root_metadata_children_text=True)

    def add_text(self, *, visible=True):
        leaf = self.node(kind='text', visible=visible)
        self.attach(leaf, self.basic_t, text=True)
        body = self.set_text(leaf, 'Additional fixture text')
        self.set_children(self.branch, [self.leaf, leaf])
        return leaf, body


class RegisteredCreditsTests(unittest.TestCase):
    def assert_rejected(self, memory, reason, *, ended=0):
        result, _ = memory.read_credits()
        self.assertFalse(result['complete'], result)
        self.assertEqual(result['error']['message'], reason)
        self.assertNotIn('root_metadata_research', result)
        self.assertNotIn('candidates', result)
        self.assertEqual(memory.ended, ended)

    def test_owned_builtin_text_reaches_native_end_with_late_body_and_no_authority(self):
        memory = CreditsMemory()
        result, requests = memory.read_credits()
        self.assertTrue(result['complete'], result.get('error'))
        metadata = result['root_metadata_research']
        self.assertTrue(metadata['native_end_verified'])
        self.assertIsNone(metadata['methods'])
        observed = metadata['display_text_research']
        self.assertTrue(observed['traversal_complete'])
        self.assertIsNone(observed['stop_reason'])
        self.assertFalse(observed['product_eligible'])
        self.assertFalse(observed['scroll_clip_verified'])
        self.assertEqual([row['text'] for row in observed['texts']], ['Fixture Credits'])
        self.assertEqual(memory.ended, 1)
        reads = [row for row in requests if row['event'] == 'attempt' and row['kind'] == 'read'
                 and row['request'][0] == memory.body_text_bytes]
        self.assertEqual([row['phase'] for row in reads], ['late_text_collection', 'late_text_recheck'])

    def test_text_cap_retains_only_the_prefix_after_native_end(self):
        memory = CreditsMemory()
        _, second_body = memory.add_text()
        with patch('native.current_credits_display_text.MAX_TEXTS', 1):
            result, requests = memory.read_credits()
        self.assertTrue(result['complete'], result.get('error'))
        metadata = result['root_metadata_research']
        self.assertTrue(metadata['native_end_verified'])
        observed = metadata['display_text_research']
        self.assertFalse(observed['traversal_complete'])
        self.assertEqual(observed['stop_reason'], 'credits_display_text_limit')
        self.assertFalse(observed['product_eligible'])
        self.assertEqual([entry['text'] for entry in observed['texts']], ['Fixture Credits'])
        self.assertFalse(any(row['kind'] == 'read' and row['request'][0] == second_body for row in requests))

        memory = CreditsMemory()
        memory.add_text()
        memory.end_override['validated'] = False
        with patch('native.current_credits_display_text.MAX_TEXTS', 1):
            self.assert_rejected(memory, 'registered_ui_native_end_unvalidated_or_late', ended=1)

    def test_hidden_sibling_is_excluded_and_visible_text_remains(self):
        memory = CreditsMemory()
        _, hidden_body = memory.add_text(visible=False)
        result, requests = memory.read_credits()
        self.assertTrue(result['complete'], result.get('error'))
        self.assertEqual([entry['text'] for entry in
                          result['root_metadata_research']['display_text_research']['texts']],
                         ['Fixture Credits'])
        self.assertFalse(any(row['kind'] == 'read' and row['request'][0] == hidden_body for row in requests))

    def test_oversized_credits_document_keeps_a_marked_prefix_through_native_end(self):
        memory = CreditsMemory()
        view, = struct.unpack_from('<Q', memory.data, memory.leaf + 0xe0)
        document, = struct.unpack_from('<Q', memory.data, view + 0x10)
        memory.pack(document + 0x20, '<Q', 101)
        result, _ = memory.capture_registered(root_metadata=True, root_metadata_path=('tfContainer',),
                                              root_metadata_children_text=True,
                                              limits=Limits(max_seconds=20, max_paragraphs=1))
        self.assertTrue(result['complete'], result.get('error'))
        metadata = result['root_metadata_research']
        self.assertTrue(metadata['native_end_verified'])
        text, = metadata['display_text_research']['texts']
        self.assertEqual(text['text'], 'Fixture Credits')
        identity = text['text_late_observation']['text_identity']
        self.assertEqual(identity['paragraph_count'], 101)
        self.assertFalse(identity['text_complete'])
        self.assertFalse(metadata['display_text_research']['product_eligible'])

    def test_unrecognized_display_type_rejects_the_whole_packet(self):
        memory = CreditsMemory()
        leaf, _ = memory.add_text()
        memory.pack(leaf, '<Q', memory.module_base + 0x04dfc0b0)
        self.assert_rejected(memory, 'display_type_unverified')

    def test_root_cannot_be_its_own_named_container(self):
        memory = CreditsMemory()
        memory.link(memory.app, 0x1d0, memory.app.copy())
        self.assert_rejected(memory, 'credits_display_current_root_unverified')

    def test_current_subtree_cannot_share_child_with_another_parent(self):
        memory = CreditsMemory()
        second = memory.node()
        memory.set_children(memory.container, [memory.branch, second])
        memory.set_children(second, [memory.leaf])
        self.assert_rejected(memory, 'credits_display_parent_mismatch')

    def test_cycle_rejected_before_following_ancestor_alias(self):
        memory = CreditsMemory()
        memory.set_children(memory.branch, [memory.container])
        # The container must retain the real root parent to reach the walker.
        memory.pack(memory.container + 0x38, '<Q', memory.root)
        self.assert_rejected(memory, 'credits_display_cycle_or_node_limit')

    def test_child_count_overflow_fails_before_array_read(self):
        memory = CreditsMemory()
        memory.pack(memory.branch + 0xe0, '<Q', 65)
        self.assert_rejected(memory, 'current_child_array_invalid_or_too_large')

    def test_end_failure_and_final_owner_change_remove_all_research(self):
        memory = CreditsMemory()
        memory.end_override['validated'] = False
        self.assert_rejected(memory, 'registered_ui_native_end_unvalidated_or_late', ended=1)
        memory = CreditsMemory()
        memory.root_changes_at_finish = True
        result, _ = memory.read_credits()
        self.assertFalse(result['complete'])
        self.assertNotIn('root_metadata_research', result)
        self.assertEqual(memory.ended, 0)


if __name__ == '__main__':
    unittest.main()
