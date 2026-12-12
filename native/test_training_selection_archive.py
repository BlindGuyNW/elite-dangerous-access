"""Offline replay of the original training research requests and replies."""
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from queue import Queue
from threading import RLock
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from native.module_watch import ModuleWatchSession
from native.registered_ui_probe import probe_registered_ui


RUNTIME = Path(__file__).resolve().parents[1] / 'runtime'
ARCHIVE = RUNTIME / 'verification' / 'phase1-menu-r113-research'
MANIFEST = RUNTIME / 'phase1-menu-r113-research-closed.json'
MANIFEST_SHA = '72e391f8118efb7c107c2152fafb9d4a2a4ff44f04e6c39929ca3cbf34d35c0c'


def _wire_request(event):
    kind, args = event['kind'], event['request']
    if kind == 'object':
        fields = ' '.join(f'{offset}:{size}' for offset, size in args['fields'])
        return f"object {args['address']} {args['vtable_rva']} {fields}"
    if kind not in ('module', 'read'):
        raise ValueError('unrecognized_recorded_request')
    return kind + ' ' + ' '.join(map(str, args))


class RecordedTrainingWire:
    """Provide an original reply only for the exact next command."""

    def __init__(self, messages, commands, attempts, start):
        self.messages = messages
        self.commands = commands
        self.attempts = attempts
        self.next_command = start

    def write(self, text):
        for request in text.splitlines():
            command = self.next_command
            if command not in self.commands:
                raise ValueError(f'training_archive_missing_reply:{command}')
            record, line = self.commands[command]
            payload = record['payload']
            if record['kind'] == 'native_packet_started':
                expected = f"begin {payload['max_commands']} {payload['max_elapsed_ms']}"
            elif record['kind'] == 'native_packet_finished':
                expected = f"end {payload['packet_id']}"
            else:
                expected = _wire_request(self.attempts[command])
            if expected != request:
                raise ValueError(f'training_archive_request_mismatch:{command}')
            self.messages.put(line)
            self.next_command += 1
        return len(text)

    def flush(self):
        pass


def _without_timing(record):
    if type(record) is dict:
        return {key: _without_timing(value) for key, value in record.items()
                if key not in ('started_at', 'finished_at', 'elapsed_seconds')}
    if type(record) is list:
        return [_without_timing(value) for value in record]
    return record


def _without_event_time(event):
    return {key: value for key, value in event.items() if key != 'at'}


class RecordedTrainingWireTests(unittest.TestCase):
    def test_rejects_different_owner_span_reordering_and_absent_native_end(self):
        messages = Queue()
        line = '{"kind":"native_pending_sample","payload":{"command_id":2}}\n'
        attempt = {'kind': 'read', 'request': [100, 1, 200, 100, 8]}
        wire = RecordedTrainingWire(messages, {2: (json.loads(line), line)}, {2: attempt}, 2)
        for request in ('read 100 1 201 100 8', 'read 100 1 200 100 9', 'end 1'):
            with self.subTest(request=request):
                with self.assertRaisesRegex(ValueError, 'training_archive_request_mismatch:2'):
                    wire.write(request + '\n')
                self.assertTrue(messages.empty())
                self.assertEqual(wire.next_command, 2)
        wire.write(_wire_request(attempt) + '\n')
        self.assertEqual(messages.get_nowait(), line)
        with self.assertRaisesRegex(ValueError, 'training_archive_missing_reply:3'):
            wire.write('end 1\n')

    def test_product_focus_and_preview_never_promote_an_unverified_selection(self):
        from native.test_session_panel_semantics import SessionPanelMemory, projection_fixture

        for selected_index, title in ((0, 'First session'), (1, 'Second session')):
            with self.subTest(selected_index=selected_index):
                memory = SessionPanelMemory()
                memory.set_text(memory.preview_text_d, title)
                menu, reads = memory.collect(1, focused_text_only=True)
                fixture = projection_fixture(memory, menu, reads)
                menu['training_list_impl_research'] = {
                    'native_end_verified': True,
                    'selection_route': {'provider_selection': {
                        'selected_visible_index_candidate': selected_index,
                        'product_eligible': False,
                        'selected': None,
                    }},
                }
                actual = fixture.prepare(expected_module_base=memory.module_base)
                self.assertEqual(actual.content.label, 'Second session')
                self.assertEqual(actual.context_texts, (('preview_title', title),))
                self.assertIsNone(actual.content.selected)

    def test_setup_skips_when_manifest_exists_but_archive_artifacts_are_absent(self):
        import sys
        import tempfile

        mod = sys.modules[__name__]
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            manifest = runtime / 'phase1-menu-r113-research-closed.json'
            payload = json.dumps({
                'closed': True,
                'session_id': 'synthetic',
                'files': {'verification/phase1-menu-r113-research/01-training-pilot/summary.json': {}},
            }).encode('utf-8')
            manifest.write_bytes(payload)
            digest = sha256(payload).hexdigest()
            with patch.object(mod, 'RUNTIME', runtime), \
                 patch.object(mod, 'MANIFEST', manifest), \
                 patch.object(mod, 'MANIFEST_SHA', digest), \
                 patch.object(mod, 'ARCHIVE', runtime / 'verification' / 'phase1-menu-r113-research'):
                with self.assertRaises(unittest.SkipTest):
                    TrainingSelectionArchiveTests.setUpClass()


class TrainingSelectionArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not MANIFEST.is_file():
            raise unittest.SkipTest('local R113 archive is not distributed')
        raw = MANIFEST.read_bytes()
        if sha256(raw).hexdigest() != MANIFEST_SHA:
            raise ValueError('training_archive_manifest_changed')
        cls.manifest = json.loads(raw)
        if cls.manifest.get('closed') is not True:
            raise ValueError('training_archive_not_closed')
        if not ARCHIVE.is_dir() or any(not (RUNTIME / rel).is_file() for rel in cls.manifest['files']):
            raise unittest.SkipTest('local R113 archive artifacts are not distributed')

    def read_sealed(self, path):
        pin = self.manifest['files'][path.relative_to(RUNTIME).as_posix()]
        raw = path.read_bytes()
        self.assertEqual(len(raw), pin['size'], path)
        self.assertEqual(sha256(raw).hexdigest(), pin['sha256'], path)
        return raw

    def replay(self, capture, *, change_toggle_before_end=False):
        folder = ARCHIVE / capture
        summary = json.loads(self.read_sealed(folder / 'summary.json'))
        self.assertIs(summary['complete'], True)
        self.assertEqual(summary['session_id'], self.manifest['session_id'])
        events = [json.loads(line) for line in self.read_sealed(folder / 'requests.jsonl').splitlines()]
        attempts = {event['collector_command_id_expected']: event for event in events
                    if event['event'] == 'attempt'}
        start, end = summary['packet_start']['command_id'], summary['packet_end']['command_id']
        self.assertEqual(list(attempts), list(range(start + 1, end)))
        commands = {}
        identity = None
        for line in self.read_sealed(folder / 'reads.jsonl').decode('utf8').splitlines(keepends=True):
            record = json.loads(line)
            payload = record['payload']
            if record['kind'] == 'native_identity':
                self.assertIsNone(identity)
                identity = payload
            command = payload.get('command_id')
            if command is not None:
                self.assertEqual(command, start + len(commands))
                commands[command] = (record, line)
        self.assertEqual(list(commands), list(range(start, end + 1)))
        self.assertEqual(identity['pid'], summary['game']['pid'])
        self.assertEqual(identity['creation_filetime'], str(summary['game']['creation']))
        self.assertEqual(identity['image_sha256'], summary['build_id'])
        self.assertEqual(identity['module_base'], summary['module_base'])

        if change_toggle_before_end:
            menu = summary['candidates'][0]['details']['menu']
            row = menu['controls'][0]
            instance, owner = int(row['as3'], 16), int(row['owner_slot'], 16)
            toggle_address = instance + int(row['fields']['_toggled']['offset'], 16)
            command, = [command for command, event in attempts.items()
                        if event['phase'] == 'end_recheck' and event['kind'] == 'read'
                        and event['request'][:4] == [toggle_address, 1, owner, instance]]
            original = commands[command][0]
            self.assertEqual(original['payload']['bytes_hex'], '01')
            changed = {**original, 'payload': {**original['payload'], 'bytes_hex': '00'}}
            commands[command] = changed, json.dumps(changed) + '\n'

        # Reuse the production wire decoder with a queue as its only transport.
        session = object.__new__(ModuleWatchSession)
        session.game = deepcopy(summary['game'])
        session.build_id = summary['build_id']
        session.module_base = int(summary['module_base'], 16)
        session.module_size = identity['module_size']
        session.command_id = start - 1
        session.packet_id = None
        session.closed = session.connection_failed = False
        session._pipelined = session._buffered_raw_chars = session.observer = None
        session.lock, session.messages, session.log, session.timeout = RLock(), Queue(), StringIO(), 1
        wire = RecordedTrainingWire(session.messages, commands, attempts, start)
        session.child = SimpleNamespace(stdin=wire, poll=lambda: None)
        emitted = []
        replay_time = time.monotonic()
        with (patch('subprocess.Popen', side_effect=AssertionError('offline_replay_only')),
              patch('time.monotonic', new=lambda: replay_time)):
            result = probe_registered_ui(session, game=session.game, session_id=summary['session_id'],
                details=True, focus_input_scope=True, training_list_impl=True, training_provider_selection=True,
                emit=emitted.append)
        if change_toggle_before_end:
            self.assertEqual(result['error']['message'], f'packet_value_changed:{hex(toggle_address)}:1')
            self.assertEqual(session.command_id, command)
            self.assertLess(wire.next_command, end)
            return result

        self.assertIs(result['complete'], True, result.get('error'))
        self.assertEqual(wire.next_command, end + 1)
        self.assertIsNone(session.packet_id)
        self.assertTrue(session.messages.empty())
        self.assertEqual(result['packet_end'], summary['packet_end'])
        self.assertEqual(commands[end][0]['kind'], 'native_packet_finished')
        self.assertEqual(commands[end][0]['payload'], result['packet_end'])
        self.assertEqual(result['request_count'], summary['request_count'])
        normalized_events = json.loads(json.dumps(emitted))
        # Older captures used individual writes for nested focus and late-text rechecks.
        # Keep the recorded dispatch markers and compare every actual request and reply.
        recorded_dispatches = {event['first_command_id_expected'] for event in events
                               if event['event'] == 'dispatched'}
        extra_dispatches = [event for event in normalized_events if event['event'] == 'dispatched'
                            and event['first_command_id_expected'] not in recorded_dispatches]
        self.assertTrue(all(event['phase'] in ('focus_input_scope', 'input_route_gate', 'late_text_recheck')
                            for event in extra_dispatches))
        for dispatch in extra_dispatches:
            start = dispatch['first_command_id_expected']
            stop = start + dispatch['request_count']
            self.assertTrue(all(attempts[command]['phase'] == dispatch['phase']
                                for command in range(start, stop)))
        self.assertEqual(list(map(_without_event_time,
                                  (event for event in normalized_events if event not in extra_dispatches))),
                         list(map(_without_event_time, events)))
        del summary['provenance']  # The CLI wrapper wrote it after the probe returned.
        self.assertEqual(_without_timing(json.loads(json.dumps(result))), _without_timing(summary))
        return result

    def test_focus_can_move_before_selection_candidate_changes(self):
        for capture, focus, selection, title, end_command in (
                ('01-training-pilot', 0, 0, 'Pilot Assessment (Tutorial)', 10613),
                ('02-training-basic-focus', 1, 0, 'Pilot Assessment (Tutorial)', 10621),
                ('03-training-basic-selected', 1, 1, 'Basic Flight', 10621)):
            with self.subTest(capture=capture):
                result = self.replay(capture)
                self.assertEqual(result['packet_end']['command_id'], end_command)
                menu = result['candidates'][0]['details']['menu']
                training = menu['training_list_impl_research']
                provider = training['selection_route']['provider_selection']
                self.assertEqual(menu['focused_index_zero_based'], focus)
                self.assertEqual([i for i, row in enumerate(menu['controls'])
                                  if row['fields']['_toggled']['value'] is True], [selection])
                self.assertEqual(menu['preview_title']['title'].strip(), title)
                self.assertEqual(provider['selected_visible_index_candidate'], selection)
                self.assertEqual(provider['filtered_source_cache']['state'], 'same_current_source_array')
                self.assertIs(training['native_end_verified'], True)
                for observation in (training, provider, menu['preview_title']):
                    self.assertIsNone(observation['selected'])
                    self.assertIs(observation['product_eligible'], False)

    def test_end_recheck_discards_stale_toggle_with_unchanged_focus(self):
        result = self.replay('02-training-basic-focus', change_toggle_before_end=True)
        self.assertIs(result['complete'], False)
        self.assertEqual(result['state'], 'invalidated')
        self.assertNotIn('candidates', result)
        self.assertNotIn('packet_end', result)


if __name__ == '__main__':
    unittest.main()
