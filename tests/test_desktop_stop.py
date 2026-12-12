import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from elite_access.desktop import Desktop, DesktopCancelled


class DesktopStopTests(unittest.TestCase):
    def test_stop_during_final_launcher_inspection_prevents_play_helper(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            helper = root / 'build/runner/desktop-helper.exe'
            helper.parent.mkdir(parents=True)
            helper.write_bytes(b'non-executable fixture')
            stop = threading.Event()
            def inspect_only(arguments, **kwargs):
                self.assertEqual(arguments[1], 'inspect')
                stop.set()
                return Mock(returncode=0, stdout=json.dumps({'kind': 'launcher',
                    'product': 'Elite Dangerous: Horizons (FORC-FDEV-DO-38-IN-40)',
                    'button': 'Play', 'enabled': True}))
            with patch('elite_access.desktop.same_process', return_value=True), \
                    patch('elite_access.desktop.subprocess.run', side_effect=inspect_only) as run:
                with self.assertRaisesRegex(DesktopCancelled, '중지 요청'):
                    Desktop(root).call('play', {'pid': 1, 'creation': 2, 'path': 'fixture'}, stop=stop)
            self.assertEqual(run.call_count, 1)


if __name__ == '__main__':
    unittest.main()
