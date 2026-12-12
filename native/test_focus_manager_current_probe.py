"""Byte-backed probe and mocked coordinator gates; never launches a process."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
import sys
from unittest.mock import Mock, patch

from native.as3_catalog import BUILD_ID
import native.focus_manager_current_probe as module
from native.test_focus_manager_current import Memory


class Session(Memory):
    def __init__(self):
        super().__init__()
        self.module_base, self.build_id, self.digest = self.base, BUILD_ID, 'fixture-only'
        self.game = {'pid': 83, 'creation': 941, 'path': str(Path('invented.exe').resolve())}
        self.pack(self.root_t + 0xe0, '<Q', self.text('OptionScreen2App', 8))
        self.end_failure = self.end_pending = False
        self.command_id, self.begin_count = 0, 0
        self.chain = {'activity': '0x780', 'resource': '0x800', 'holder': '0x880',
            'movie': '0x900', 'script_root': '0x980', 'root': hex(self.root),
            'root_owner_slot': hex(self.root_slot)}

    def read(self, *args):
        self.command_id += 1
        return super().read(*args)

    def begin(self, *args):
        self.begin_count += 1
        return {'validated': False, 'pending': True}

    def end(self):
        if self.end_failure: raise ValueError('invented_end_failure')
        return {'validated': not self.end_pending, 'pending': self.end_pending}


class ProbeTests(unittest.TestCase):
    def capture(self, s, *, compare=False, callbacks=1, end_chain=None, game=None,
                options_change=None, options_end=None):
        input_packet = Mock()
        current = {'chain': s.chain, 'callback_registry': {'methods': {
            'OnInputButton': {'callbacks': [{'target': {'method': s.method}}] * callbacks}}}}
        input_packet.collect.return_value = current
        input_packet.chain.return_value = s.chain if end_chain is None else end_chain
        leaf = {'as3': hex(s.focus_s), 'traits': hex(s.focus_t), 'display': hex(s.focus_d),
                'class': {'qualified_name': 'fixture::ChosenControl'}}
        options = {'chain': copy.deepcopy(s.chain), 'focused_leaf_candidate': leaf,
                   'nodes': [{'fixture': 'independently collected content path'}]}
        if options_change: options_change(options)
        option_packet = Mock()
        option_packet.collect_path.return_value = options
        option_packet.menu.chain.return_value = options['chain'] if options_end is None else options_end
        with patch.object(module, 'InputReceiverPacket', return_value=input_packet), \
                patch.object(module, 'ControlOptionsPacket', return_value=option_packet), \
                patch.object(module, 'read_focused_control', return_value={'fixture_summary': True}):
            result = module.probe_focus_manager_current(s, owner=0x780, owner_kind='control_options',
                game=s.game if game is None else game, session_id='invented', compare_options=compare)
        if compare and result['complete']:
            option_packet.collect_path.assert_called_once_with(0x780, ['content'], follow_focus=True)
        return result

    def assert_invalidated(self, result):
        self.assertFalse(result['complete'], result)
        for key in ('chain', 'callback_registry', 'focus_manager_current', 'control_options', 'focus_comparison'):
            self.assertNotIn(key, result)
        self.assertFalse(result['product_eligible'])

    def test_composed_byte_reader_plus_exact_same_packet_control_comparison(self):
        r = self.capture(Session(), compare=True)
        self.assertTrue(r['complete'], r.get('error'))
        self.assertTrue(r['focus_comparison']['same_as3_traits_display'])
        self.assertFalse(r['focus_comparison']['current_input_target_verified'])
        self.assertFalse(r['global_uniqueness_verified'])
        self.assertFalse(r['product_eligible'])
        self.assertEqual(r['focus_manager_current']['methods']['getFocus']['method_id'], 17)

    def test_target_traits_display_class_or_owner_difference_is_not_address_only_match(self):
        changes = {
            'as3': lambda o: o['focused_leaf_candidate'].update(as3='0x1000'),
            'traits': lambda o: o['focused_leaf_candidate'].update(traits='0x1000'),
            'display': lambda o: o['focused_leaf_candidate'].update(display='0x1000'),
            'class': lambda o: o['focused_leaf_candidate']['class'].update(qualified_name='fixture::Different'),
            'resource': lambda o: o['chain'].update(resource='0x1000'),
            'root': lambda o: o['chain'].update(root='0x1000'),
            'null': lambda o: o.update(focused_leaf_candidate=None),
        }
        for reason, change in changes.items():
            with self.subTest(reason=reason):
                self.assert_invalidated(self.capture(Session(), compare=True, options_change=change))

    def test_native_end_pending_failure_owner_changes_and_callback_ambiguity_drop_all(self):
        for failure in ('end', 'pending', 'owner', 'options_owner', 'callbacks'):
            s = Session()
            s.end_failure, s.end_pending = failure == 'end', failure == 'pending'
            with self.subTest(failure=failure):
                self.assert_invalidated(self.capture(s, compare=True,
                    callbacks=2 if failure == 'callbacks' else 1,
                    end_chain={} if failure == 'owner' else None,
                    options_end={} if failure == 'options_owner' else None))

    def test_final_uncached_recheck_rejects_pointer_change_after_helper_return(self):
        s = Session()
        real = module.read_focus_manager_current
        def changed(*args, **kwargs):
            result = real(*args, **kwargs)
            s.pack(s.instance + s.focus_offset, '<Q', s.root_s)
            return result
        with patch.object(module, 'read_focus_manager_current', side_effect=changed):
            r = self.capture(s)
        self.assert_invalidated(r)
        self.assertIn('packet_value_changed', r['error']['message'])

    def test_identity_build_and_invalid_option_reject_before_packet_begin(self):
        for field in ('pid', 'creation', 'path', 'build'):
            s, game = Session(), None
            if field == 'build': s.build_id = 'wrong'
            else:
                game = dict(s.game)
                game[field] = str(Path('other.exe').resolve()) if field == 'path' else game[field] + 1
            with self.subTest(field=field):
                self.assert_invalidated(self.capture(s, game=game))
                self.assertEqual(s.begin_count, 0)
        s = Session()
        with self.assertRaisesRegex(ValueError, 'contract_invalid'):
            module.probe_focus_manager_current(s, owner=0x780, owner_kind='main_menu',
                game=s.game, session_id='invented', compare_options=True)
        self.assertEqual(s.begin_count, 0)

    def test_complete_null_is_unknown_and_never_satisfies_content_leaf_comparison(self):
        s = Session()
        s.pack(s.instance + s.focus_offset, '<Q', 0)
        r = self.capture(s)
        self.assertTrue(r['complete'], r.get('error'))
        self.assertIsNone(r['focus_manager_current']['current_focus'])
        self.assert_invalidated(self.capture(s, compare=True))

    def test_cli_late_coordinator_change_invalidates_nested_success(self):
        s = Session()
        state = {'game': s.game, 'runner': s.game, 'session_id': 'invented',
                 'launch_token': 'old', 'build_id': BUILD_ID}
        success = self.capture(s, compare=True)
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(module, 'require_current_state', side_effect=[
                    (state, None, {}), (state, None, {}), ({**state, 'launch_token': 'changed'}, None, {})]), \
                patch.object(module, 'BatchWatchSession') as factory, \
                patch.object(module, 'probe_focus_manager_current', return_value=success), \
                patch('builtins.print'):
            factory.return_value.__enter__.return_value = s
            output = Path(directory) / 'new'
            code = module.main(['--state', 'synthetic', '--owner', '0x780', '--owner-kind', 'control_options',
                '--collector', 'never-started', '--compare-control-options', '--output', str(output)])
            result = json.loads((output / 'summary.json').read_text())
        self.assertEqual(code, 2)
        self.assert_invalidated(result)

    def test_cli_preopen_identity_change_never_constructs_session(self):
        s = Session()
        state = {'game': s.game, 'runner': s.game, 'session_id': 'invented', 'launch_token': 'a', 'build_id': BUILD_ID}
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(module, 'require_current_state', side_effect=[
                    (state, None, {}), ({**state, 'session_id': 'replacement'}, None, {})]), \
                patch.object(module, 'BatchWatchSession') as factory, patch('builtins.print'):
            output = Path(directory) / 'new'
            code = module.main(['--state', 'synthetic', '--owner', '0x780', '--owner-kind', 'control_options',
                '--collector', 'never-started', '--output', str(output)])
            result = json.loads((output / 'summary.json').read_text())
        factory.assert_not_called()
        self.assertEqual(code, 2)
        self.assert_invalidated(result)

    def test_full_control_options_byte_paths_and_labels_join_without_mocked_semantics(self):
        # Existing helpers allocate at 0x10000; this slice's invented ABC heap
        # ends below it. Only byte arrays are composed, never actual processes.
        from native.test_control_options_semantics import SemanticMemory
        from native.control_options_probe import ControlOptionsChain

        class CurrentInput:
            def __init__(self, io, base, kind, **kwargs):
                self.reader = ControlOptionsChain(io, base, [])
            def chain(self, owner): return self.reader.chain(owner)
            def collect(self, owner):
                return {'chain': self.chain(owner), 'callback_registry': {'methods': {
                    'OnInputButton': {'callbacks': [{'target': {'method': fm.method}}]}}}}

        for index, value in ((0, 'Copper & Ivory'), (1, None), (2, '[K]')):
            memory, fm = SemanticMemory(), Memory()
            self.assertLess(fm.next, 0x10000)
            memory.data[:fm.next] = fm.data[:fm.next]
            fm.data = memory.data
            memory.select(index)
            target = memory.rows[index] if index == 1 else memory.leaves[index]
            fm.pack(fm.instance + fm.focus_offset, '<Q', memory.s(target))
            with patch.object(module, 'InputReceiverPacket', CurrentInput):
                result = module.probe_focus_manager_current(memory, owner=memory.activity,
                    owner_kind='control_options', game=memory.game, session_id='bytes-only', compare_options=True)
            with self.subTest(index=index):
                self.assertTrue(result['complete'], result.get('error'))
                self.assertEqual(result['control_options']['focused_summary']['value'], value)
                self.assertEqual(result['control_options']['focused_summary']['label'], memory.captions[index])
                self.assertTrue(result['focus_comparison']['named_focus_and_current_content_leaf_agree'])
                self.assertFalse(result['focus_comparison']['global_focus_verified'])
            if index == 2:
                memory.pack(memory.s(memory.binding_peer) + 0x2b0, '<B', 1)
                with patch.object(module, 'InputReceiverPacket', CurrentInput):
                    rejected = module.probe_focus_manager_current(memory, owner=memory.activity,
                        owner_kind='control_options', game=memory.game, session_id='bytes-only', compare_options=True)
                self.assert_invalidated(rejected)
                self.assertIn('binding_renderer_unique_focus_disagrees', rejected['error']['message'])


if __name__ == '__main__':
    unittest.main()
