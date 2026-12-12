"""Filesystem fixtures and mocked dispatch only."""
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from elite_access import desktop


class SteamLauncherEntryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.apps = self.root / 'A Custom Library' / 'steamapps'
        self.launcher = self.apps / 'common' / 'Elite Dangerous' / 'EDLaunch.exe'
        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_bytes(b'not an executable')
        self.manifest = self.apps / 'appmanifest_359320.acf'
        self.write_manifest()
        self.target = {'pid': 37, 'creation': 80, 'path': str(self.launcher)}
        self.driver = desktop.Desktop(self.root)
        self.now = 0.0
        self.enumerate = self.mock('processes', return_value=[])
        self.open_uri = self.mock('os.startfile', create=True)
        self.popen = self.mock('subprocess.Popen')
        self.mock('time.monotonic', side_effect=lambda: self.now)
        self.mock('time.sleep', side_effect=self.advance)
        p = patch.object(self.driver, 'call', return_value={'kind': 'launcher', 'button': 'Play',
            'product': 'Elite Dangerous: Horizons (FORC-FDEV-DO-38-IN-40)', 'enabled': True})
        self.inspect = p.start()
        self.addCleanup(p.stop)

    def mock(self, name, **kwargs):
        p = patch('elite_access.desktop.' + name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def advance(self, duration):
        self.now += duration

    def write_manifest(self, *, appid='359320', directory='Elite Dangerous', extra=''):
        text = (f'"AppState"\n{{\n "appid" "{appid}"\n "name" "Elite Dangerous"\n'
                f' "installdir" "{directory}"\n "InstalledDepots" {{ "1" {{ "size" "2" }} }}\n'
                f' {extra}\n}}\n')
        self.manifest.write_text(text, encoding='utf-8-sig')

    def ready_after_dispatch(self):
        self.enumerate.side_effect = [[], [], [], [self.target], [self.target]]

    def launch(self, *, stop=None):
        return self.driver.launcher(str(self.launcher), stop=stop)

    def assert_no_dispatch(self):
        self.open_uri.assert_not_called()
        self.popen.assert_not_called()

    def test_fixed_uri_once_then_current_process_and_uia(self):
        self.ready_after_dispatch()
        self.inspect.side_effect = [{'kind': 'launcher_initializing', 'reason': 'no_visible_primary_window'},
                                    {'kind': 'launcher_login_required', 'button': 'Log In', 'enabled': True}]
        self.assertEqual(self.launch(), self.target)
        self.open_uri.assert_called_once_with('steam://rungameid/359320')
        self.popen.assert_not_called()
        self.assertEqual([c.args for c in self.inspect.call_args_list],
                         [('inspect', self.target), ('inspect', self.target)])

    def test_existing_target_is_inspected_without_another_launch(self):
        self.manifest.unlink()
        self.enumerate.return_value = [self.target]
        self.assertEqual(self.launch(), self.target)
        self.inspect.assert_called_once()
        self.assert_no_dispatch()

    def test_target_appearing_during_manifest_read_is_not_launched_again(self):
        self.enumerate.side_effect = [[], [self.target]]
        self.assertEqual(self.launch(), self.target)
        self.inspect.assert_called_once()
        self.assert_no_dispatch()

    def test_duplicate_targets_appearing_during_manifest_read_fail_closed(self):
        self.enumerate.side_effect = [[], [self.target, {**self.target, 'pid': 38}]]
        with self.assertRaisesRegex(RuntimeError, '여러 개'):
            self.launch()
        self.assert_no_dispatch()
        self.inspect.assert_not_called()

    def test_manifest_missing_wrong_or_damaged_never_falls_back(self):
        self.manifest.unlink()
        with self.assertRaisesRegex(RuntimeError, 'Steam 매니페스트'):
            self.launch()
        fixtures = (
            b'"AppState" { "appid" "7" "installdir" "Elite Dangerous" }',
            b'"AppState" { "appid" "359320" "installdir" "Other Install" }',
            b'"AppState" { "appid" "359320" "installdir" "Elite Dangerous"',
            b'"AppState" { "appid" "359320" "APPID" "359320" "installdir" "Elite Dangerous" }',
            b'"AppState" { "appid" "359320" "installdir" "Elite Dangerous" "installdir" "Other Install" }',
            b'"AppState" { "nested" { "appid" "359320" } "installdir" "Elite Dangerous" }',
            b'"AppState" { "appid" "359320" "installdir" "Elite Dangerous" } extraneous',
            b'"AppState" { "appid" "359320" "installdir" "../Elite Dangerous" }',
            b'"AppState" { "appid" "359320" "installdir" "C:Elite Dangerous" }',
            b'\xff',
        )
        for fixture in fixtures:
            with self.subTest(fixture=fixture):
                self.manifest.write_bytes(fixture)
                with self.assertRaisesRegex(RuntimeError, 'Steam 매니페스트'):
                    self.launch()
        self.assert_no_dispatch()
        self.inspect.assert_not_called()

    def test_disagreement_with_existing_other_install_launcher_fails(self):
        other = self.apps / 'common' / 'Another Game' / 'EDLaunch.exe'
        other.parent.mkdir()
        other.write_bytes(b'fixture')
        self.write_manifest(directory='Another Game')
        with self.assertRaisesRegex(RuntimeError, 'Steam 매니페스트'):
            self.launch()
        self.assert_no_dispatch()

    def test_manifest_does_not_supply_a_uri_or_arguments(self):
        self.write_manifest(extra='"launch" "steam://rungameid/1" // ignored metadata')
        self.ready_after_dispatch()
        self.assertEqual(self.launch(), self.target)
        self.open_uri.assert_called_once_with('steam://rungameid/359320')

    def test_missing_launcher_and_oversize_manifest_fail_closed(self):
        self.launcher.unlink()
        with self.assertRaisesRegex(RuntimeError, 'Steam 매니페스트'):
            self.launch()
        self.launcher.write_bytes(b'fixture')
        self.manifest.write_bytes(b' ' * (desktop._MANIFEST_LIMIT + 1))
        with self.assertRaisesRegex(RuntimeError, 'Steam 매니페스트'):
            self.launch()
        self.assert_no_dispatch()

    def test_foreign_resolved_target_from_lexical_steam_path_fails_closed(self):
        foreign = self.root / 'Frontier' / 'EDLaunch.exe'
        real_resolve = Path.resolve

        def resolve(path, *args, **kwargs):
            return foreign if path == self.launcher else real_resolve(path, *args, **kwargs)

        with patch.object(Path, 'resolve', new=resolve):
            with self.assertRaisesRegex(RuntimeError, 'Steam 라이브러리 밖'):
                self.launch()
        self.assert_no_dispatch()

    def test_resolved_steam_target_normalizes_a_non_steam_alias(self):
        alias = self.root / 'Alias' / 'EDLaunch.exe'
        real_resolve = Path.resolve

        def resolve(path, *args, **kwargs):
            return self.launcher if path == alias else real_resolve(path, *args, **kwargs)

        self.enumerate.return_value = [self.target]
        with patch.object(Path, 'resolve', new=resolve):
            self.assertEqual(self.driver.launcher(str(alias)), self.target)
        self.assert_no_dispatch()

    def test_library_alias_with_same_resolved_steam_layout_can_dispatch(self):
        alias_apps = self.root / 'Alias Library' / 'steamapps'
        alias = alias_apps / 'common' / 'Elite Dangerous' / 'EDLaunch.exe'
        real_resolve = Path.resolve

        def resolve(path, *args, **kwargs):
            if path == alias:
                return self.launcher
            if path == alias_apps:
                return self.apps
            return real_resolve(path, *args, **kwargs)

        self.ready_after_dispatch()
        with patch.object(Path, 'resolve', new=resolve):
            self.assertEqual(self.driver.launcher(str(alias)), self.target)
        self.open_uri.assert_called_once_with('steam://rungameid/359320')

    def test_non_steam_uses_original_exe_and_working_directory(self):
        other = self.root / 'Frontier' / 'EDLaunch.exe'
        target = {**self.target, 'path': str(other)}
        self.enumerate.side_effect = [[], [target]]
        self.assertEqual(self.driver.launcher(str(other)), target)
        self.popen.assert_called_once_with([str(other)], cwd=str(other.parent))
        self.open_uri.assert_not_called()

    def test_protocol_dispatch_error_never_falls_back(self):
        self.open_uri.side_effect = OSError('mock protocol failure')
        with self.assertRaisesRegex(RuntimeError, 'Steam 링크'):
            self.launch()
        self.popen.assert_not_called()
        self.inspect.assert_not_called()

    def test_uri_dispatch_is_not_process_or_readiness_evidence(self):
        other = {**self.target, 'path': str(self.root / 'Other' / 'EDLaunch.exe')}
        self.enumerate.return_value = [other]
        with self.assertRaisesRegex(RuntimeError, '시간이 초과'):
            self.launch()
        self.assertEqual(self.now, 30)
        self.open_uri.assert_called_once()
        self.inspect.assert_not_called()
        self.popen.assert_not_called()

    def test_stop_and_existing_deadline_rechecked_after_manifest_read(self):
        verify = desktop._verify_steam_entry
        for stopped in (True, False):
            self.now = 0
            stop = threading.Event()

            def validated(*args):
                verify(*args)
                if stopped:
                    stop.set()
                else:
                    self.advance(30)

            with self.subTest(stopped=stopped), patch.object(desktop, '_verify_steam_entry', side_effect=validated):
                exception = desktop.DesktopCancelled if stopped else RuntimeError
                with self.assertRaises(exception):
                    self.launch(stop=stop)
        self.assert_no_dispatch()


if __name__ == '__main__':
    unittest.main()
