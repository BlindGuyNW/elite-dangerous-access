"""Compare the registered dialog diagnostic with closed R101 native responses."""
import hashlib
from io import StringIO
import json
from pathlib import Path
from queue import Queue
from threading import RLock
from types import SimpleNamespace
import unittest

from native import registered_ui_probe as probe
from native.module_watch import ModuleWatchSession


RUNTIME = Path(__file__).resolve().parents[1] / 'runtime'
MANIFEST = RUNTIME / 'phase1-menu-r101-research-closed.json'
MANIFEST_SHA256 = 'ea78b3c5634dcb40810373fede1286818fbe482705880deca7d3fd90d66ef495'
CAPTURES = RUNTIME / 'verification' / 'phase1-menu-r101-research'


def _command(request):
    kind, args = request['kind'], request['request']
    if kind == 'object':
        fields = ' '.join(f'{offset}:{size}' for offset, size in args['fields'])
        return f"object {args['address']} {args['vtable_rva']} {fields}"
    return kind + ' ' + ' '.join(map(str, args))


class _RecordedWire:
    """Serve the next original response only for the exact outgoing command."""

    def __init__(self, queue, entries):
        self.queue = queue
        self.entries = iter(entries)
        self.consumed = 0

    def write(self, text):
        for sent in text.splitlines():
            recorded, response = next(self.entries, (None, None))
            if sent != recorded:
                raise ValueError(f'archived_command_mismatch:{self.consumed + 1}:{recorded!r}:{sent!r}')
            self.queue.put(response)
            self.consumed += 1

    def flush(self):
        pass


class RegisteredDialogArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not MANIFEST.is_file():
            raise unittest.SkipTest('clone-local R101 closed capture is not distributed')
        manifest = MANIFEST.read_bytes()
        if hashlib.sha256(manifest).hexdigest() != MANIFEST_SHA256:
            raise ValueError('R101 closure digest changed')
        document = json.loads(manifest)
        if document.get('closed') is not True:
            raise ValueError('R101 capture is not closed')
        cls.pins = document['files']
        if not CAPTURES.is_dir() or any(not (RUNTIME / rel).is_file() for rel in cls.pins):
            raise unittest.SkipTest('clone-local R101 capture artifacts are not distributed')
        cls.session_id = document['session_id']

    def _artifact(self, path):
        raw = path.read_bytes()
        self.assertEqual(self.pins[path.relative_to(RUNTIME).as_posix()],
                         {'sha256': hashlib.sha256(raw).hexdigest(), 'size': len(raw)})
        return raw

    def _replay(self, capture):
        folder = CAPTURES / capture
        archived = json.loads(self._artifact(folder / 'summary.json'))
        self.assertIs(archived['complete'], True)
        self.assertEqual(archived['session_id'], self.session_id)
        requests = [json.loads(line) for line in self._artifact(folder / 'requests.jsonl').splitlines()]
        records = [(json.loads(line), line.decode('utf-8'))
                   for line in self._artifact(folder / 'reads.jsonl').splitlines(keepends=True)]
        identity, = [row['payload'] for row, _ in records if row['kind'] == 'native_identity']
        first, last = (archived[k] for k in ('packet_start', 'packet_end'))
        self.assertEqual(identity['pid'], archived['game']['pid'])
        self.assertEqual(identity['creation_filetime'], str(archived['game']['creation']))
        self.assertEqual(identity['image_sha256'], archived['build_id'])
        self.assertEqual(identity['module_base'], archived['module_base'])
        self.assertEqual(first['command_id'], first['packet_id'])
        self.assertEqual(last['command_id'] - first['command_id'] - 1, archived['request_count'])
        self.assertEqual(last['commands'], archived['request_count'])
        for event in ('attempt', 'completed'):
            self.assertEqual([row['collector_command_id_expected'] for row in requests
                              if row['event'] == event],
                             list(range(first['command_id'] + 1, last['command_id'])))
        outgoing = [f"begin {first['max_commands']} {first['max_elapsed_ms']}"]
        outgoing += [_command(row) for row in requests if row['event'] == 'attempt']
        outgoing += [f"end {first['packet_id']}"]
        with_ids = [(row['payload']['command_id'], response) for row, response in records
                    if 'command_id' in row['payload']]
        self.assertEqual([key for key, _ in with_ids],
                         list(range(first['command_id'], last['command_id'] + 1)))
        self.assertEqual(json.loads(with_ids[0][1])['payload'], first)
        self.assertEqual(json.loads(with_ids[-1][1])['payload'], last)

        session = object.__new__(ModuleWatchSession)
        session.game = archived['game']
        session.build_id = archived['build_id']
        session.module_size = identity['module_size']
        session.module_base = int(identity['module_base'], 0)
        session.command_id = first['command_id'] - 1
        session.packet_id = None
        session.closed = session.connection_failed = False
        session._pipelined = session.observer = None
        session._buffered_raw_chars = None
        session.lock, session.messages, session.log = RLock(), Queue(), StringIO()
        session.timeout = 1
        wire = _RecordedWire(session.messages, zip(outgoing, (line for _, line in with_ids), strict=True))
        session.child = SimpleNamespace(stdin=wire, poll=lambda: None)
        emitted = []
        actual = probe.probe_registered_ui(
            session, game=session.game, session_id=archived['session_id'], dialog_text=True,
            limits=probe.Limits(max_requests=first['max_commands'],
                                max_seconds=first['max_elapsed_ms'] / 1000),
            emit=emitted.append,
        )
        self.assertIs(actual['complete'], True, actual.get('error'))
        self.assertEqual(wire.consumed, len(outgoing))
        self.assertIsNone(session.packet_id)
        self.assertTrue(session.messages.empty())
        self.assertEqual(actual['packet_end'], last)
        self.assertEqual(session.log.getvalue(), ''.join(line for _, line in with_ids))
        for old, new in zip(requests, emitted, strict=True):
            self.assertEqual({k: v for k, v in old.items() if k != 'at'},
                             {k: v for k, v in json.loads(json.dumps(new)).items() if k != 'at'})
        diagnostic = actual['dialog_text_research']
        self.assertEqual(diagnostic, archived['dialog_text_research'])
        self.assertIs(diagnostic['native_end_verified'], True)
        self.assertIs(diagnostic['product_eligible'], False)
        self.assertIs(diagnostic['topmost_dialog_verified'], False)
        self.assertIsNone(diagnostic['current_focus'])
        return diagnostic

    def test_solo_loading_previous_capture_has_no_registered_dialog(self):
        absent = self._replay('solo-loading-dialog-watch/attempt05')
        self.assertEqual(absent['state'], 'registered_dialog_absent')
        self.assertIsNone(absent['observation'])

    def test_solo_loading_observes_title_and_empty_body(self):
        shown = self._replay('solo-loading-dialog-watch/attempt06')
        self.assertEqual(shown['state'], 'text_fields_observed')
        title, body = (shown['observation'][field] for field in ('title', 'body'))
        self.assertEqual(title['text'], 'Loading game')
        self.assertEqual(body['text'], '')
        self.assertNotEqual(title['display'], body['display'])


class RegisteredDialogArchiveGuardTests(unittest.TestCase):
    def test_setup_skips_when_manifest_exists_but_capture_artifacts_are_absent(self):
        import sys
        import tempfile
        from unittest.mock import patch

        mod = sys.modules[__name__]
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            manifest = runtime / 'phase1-menu-r101-research-closed.json'
            payload = json.dumps({
                'closed': True,
                'session_id': 'synthetic',
                'files': {'verification/phase1-menu-r101-research/solo-loading-dialog-watch/attempt05/summary.json': {}},
            }).encode('utf-8')
            manifest.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()
            with patch.object(mod, 'RUNTIME', runtime), \
                 patch.object(mod, 'MANIFEST', manifest), \
                 patch.object(mod, 'MANIFEST_SHA256', digest), \
                 patch.object(mod, 'CAPTURES', runtime / 'verification' / 'phase1-menu-r101-research'):
                with self.assertRaises(unittest.SkipTest):
                    RegisteredDialogArchiveTests.setUpClass()
