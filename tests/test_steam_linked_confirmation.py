"""Only fixture metadata and mocked process, helper, URI and clock APIs."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from elite_access import desktop


LINKED = {'kind': 'launcher_login_required', 'button': 'log in with steam', 'enabled': True,
          'steam_linked_confirmation': True}
REQUESTED = {'kind': 'launcher_steam_confirmation_requested', 'requested': True}
LOGIN = {'kind': 'launcher_login_required', 'button': 'Log In', 'enabled': True}
LOADING = {'kind': 'launcher_initializing', 'reason': 'missing_launcher_controls'}
READY = {'kind': 'launcher', 'button': 'Play', 'enabled': True,
         'product': 'Elite Dangerous: Horizons (FORC-FDEV-DO-38-IN-40)'}


class SteamLinkedConfirmationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        self.driver = desktop.Desktop(root)
        self.driver.helper.parent.mkdir(parents=True)
        self.driver.helper.write_bytes(b'not executable')
        self.apps = root / 'Library' / 'steamapps'
        self.launcher = self.apps / 'common' / 'Elite Dangerous' / 'EDLaunch.exe'
        self.launcher.parent.mkdir(parents=True)
        self.launcher.write_bytes(b'not executable')
        self.manifest = self.apps / 'appmanifest_359320.acf'
        self.manifest.write_text('"AppState" { "appid" "359320" "installdir" "Elite Dangerous" }', encoding='utf-8')
        self.target = {'pid': 37, 'creation': 99, 'path': str(self.launcher)}
        self.now = 0.0
        self.find = self.mock('processes', return_value=[self.target])
        self.same = self.mock('same_process', return_value=True)
        self.run = self.mock('subprocess.run')
        self.uri = self.mock('os.startfile', create=True)
        self.popen = self.mock('subprocess.Popen')
        self.mock('time.monotonic', side_effect=lambda: self.now)
        self.mock('time.sleep', side_effect=self.advance)

    def mock(self, name, **kwargs):
        p = patch('elite_access.desktop.' + name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def advance(self, amount):
        self.now += amount

    @staticmethod
    def result(state):
        return Mock(returncode=0, stdout=json.dumps(state))

    def respond(self, *states):
        self.run.side_effect = [self.result(state) for state in states]

    def launch(self, **kwargs):
        return self.driver.launcher(str(self.launcher), **kwargs)

    def actions(self):
        return [call.args[0][1] for call in self.run.call_args_list]

    def test_existing_linked_launcher_confirms_once_then_waits_for_play(self):
        self.respond(LINKED, REQUESTED, LINKED, LOADING, {**READY, 'enabled': False}, READY)
        self.assertEqual(self.launch(), self.target)
        self.assertEqual(self.actions(), ['inspect', 'confirm-steam', 'inspect', 'inspect', 'inspect', 'inspect'])
        self.assertEqual(self.run.call_args_list[1].args[0][2:], ['37', '99', str(self.launcher)])
        self.uri.assert_not_called()
        self.popen.assert_not_called()

    def test_new_steam_uri_then_one_confirmation(self):
        self.find.side_effect = [[], [], [self.target], [self.target]]
        self.respond(LINKED, REQUESTED, READY)
        self.assertEqual(self.launch(), self.target)
        self.uri.assert_called_once_with('steam://rungameid/359320')
        self.popen.assert_not_called()
        self.assertEqual(self.actions(), ['inspect', 'confirm-steam', 'inspect'])

    def test_manifest_read_again_before_any_confirmation(self):
        self.find.side_effect = [[], [], [self.target]]

        def after_start(*args, **kwargs):
            self.manifest.unlink()
            return self.result(LINKED)

        self.run.side_effect = after_start
        with self.assertRaisesRegex(RuntimeError, 'Steam 매니페스트'):
            self.launch()
        self.uri.assert_called_once()
        self.assertEqual(self.actions(), ['inspect'])

    def test_existing_linked_launcher_requires_a_matching_manifest(self):
        self.manifest.write_text('"AppState" { "appid" "1" "installdir" "Elite Dangerous" }', encoding='utf-8')
        self.respond(LINKED)
        with self.assertRaisesRegex(RuntimeError, 'Steam 매니페스트'):
            self.launch()
        self.assertEqual(self.actions(), ['inspect'])
        self.uri.assert_not_called()

    def test_non_steam_never_confirms_even_if_a_read_result_claims_support(self):
        other = str(self.launcher.parents[4] / 'Frontier' / 'EDLaunch.exe')
        target = {**self.target, 'path': other}
        self.find.return_value = [target]
        self.respond(LINKED)
        self.assertEqual(self.driver.launcher(other), target)
        self.assertEqual(self.actions(), ['inspect'])
        with self.assertRaisesRegex(RuntimeError, '런처 경로'):
            self.driver.call('confirm-steam', target)
        self.assertEqual(self.actions(), ['inspect'])

    def test_generic_or_unavailable_auth_remains_user_handoff(self):
        for state in (LOGIN, {**LINKED, 'steam_linked_confirmation': False},
                      {**LINKED, 'steam_linked_confirmation': 1}, {**LINKED, 'enabled': False},
                      {**LINKED, 'enabled': 1}, {**LINKED, 'button': 'login with steam'},
                      {**LINKED, 'button': 'Login with a different Frontier Account'}):
            with self.subTest(state=state):
                self.run.reset_mock()
                self.respond(state)
                self.assertEqual(self.launch(), self.target)
                self.assertEqual(self.actions(), ['inspect'])

    def test_generic_auth_after_one_confirmation_remains_user_handoff(self):
        self.respond(LINKED, REQUESTED, LOGIN)
        self.assertEqual(self.launch(), self.target)
        self.assertEqual(self.actions(), ['inspect', 'confirm-steam', 'inspect'])

    def test_uncertain_helper_result_is_not_retried(self):
        for response in (Mock(returncode=1, stderr='linked Steam and other launcher states are ambiguous'),
                         self.result({**REQUESTED, 'requested': 1}),
                         self.result({'kind': 'launcher', 'requested': True})):
            with self.subTest(response=response):
                self.run.reset_mock()
                self.run.side_effect = [self.result(LINKED), response]
                with self.assertRaises(RuntimeError):
                    self.launch()
                self.assertEqual(self.actions(), ['inspect', 'confirm-steam'])

    def test_same_linked_screen_uses_original_deadline_without_repeating(self):
        def respond(arguments, **kwargs):
            self.assertGreater(kwargs['timeout'], 0)
            return self.result(REQUESTED if arguments[1] == 'confirm-steam' else LINKED)

        self.run.side_effect = respond
        with self.assertRaisesRegex(RuntimeError, 'Steam 확인 후.*시간이 초과'):
            self.launch()
        self.assertEqual(self.actions().count('confirm-steam'), 1)
        self.assertEqual(set(self.actions()), {'inspect', 'confirm-steam'})
        self.assertEqual(self.now, 30)

    def test_manifest_check_cost_counts_toward_shared_deadline(self):
        verify = desktop._verify_steam_entry

        def later(*args):
            verify(*args)
            self.advance(29)

        def late_inspect(*args, **kwargs):
            self.advance(1)
            return self.result(LINKED)

        self.run.side_effect = late_inspect
        with patch.object(desktop, '_verify_steam_entry', side_effect=later):
            with self.assertRaisesRegex(RuntimeError, 'Steam 확인 요청 시간이 초과'):
                self.launch()
        self.assertEqual(self.actions(), ['inspect'])

    def test_stop_after_manifest_check_prevents_confirmation(self):
        stop = threading.Event()
        verify = desktop._verify_steam_entry
        self.respond(LINKED)

        def stopped(*args):
            verify(*args)
            stop.set()

        with patch.object(desktop, '_verify_steam_entry', side_effect=stopped):
            with self.assertRaises(desktop.DesktopCancelled):
                self.launch(stop=stop)
        self.assertEqual(self.actions(), ['inspect'])

    def test_process_replacement_before_confirmation_is_not_invoked(self):
        self.same.side_effect = [True, True, True, False]
        self.respond(LINKED)
        with self.assertRaisesRegex(RuntimeError, '프로세스가 변경'):
            self.launch()
        self.assertEqual(self.actions(), ['inspect'])

    def test_stop_during_final_identity_check_prevents_helper_dispatch(self):
        for action in ('confirm-steam', 'close'):
            with self.subTest(action=action):
                stop = threading.Event()
                self.same.reset_mock()
                self.run.reset_mock()
                self.run.return_value = self.result(REQUESTED)

                def stop_during_identity(target):
                    self.assertIs(target, self.target)
                    if self.same.call_count == 2:
                        stop.set()
                    return True

                self.same.side_effect = stop_during_identity
                with self.assertRaises(desktop.DesktopCancelled):
                    self.driver.call(action, self.target, stop=stop)
                self.assertEqual(self.same.call_count, 2)
                self.assertTrue(stop.is_set())
                self.run.assert_not_called()

    def test_stop_during_final_play_identity_check_prevents_play_dispatch(self):
        stop = threading.Event()
        self.run.return_value = self.result(READY)

        def stop_during_identity(target):
            self.assertIs(target, self.target)
            if self.same.call_count == 5:
                stop.set()
            return True

        self.same.side_effect = stop_during_identity
        with self.assertRaises(desktop.DesktopCancelled):
            self.driver.call('play', self.target, stop=stop)
        self.assertEqual(self.same.call_count, 5)
        self.assertTrue(stop.is_set())
        self.assertEqual(self.actions(), ['inspect'])

    def test_process_replacement_after_confirmation_is_not_followed(self):
        self.find.side_effect = [[self.target], [{**self.target, 'creation': 101}]]
        self.respond(LINKED, REQUESTED)
        with self.assertRaisesRegex(RuntimeError, '프로세스가 변경'):
            self.launch()
        self.assertEqual(self.actions(), ['inspect', 'confirm-steam'])

    def test_duplicate_launcher_prevents_inspection_or_confirmation(self):
        self.find.return_value = [self.target, {**self.target, 'pid': 38}]
        with self.assertRaisesRegex(RuntimeError, '여러 개'):
            self.launch()
        self.run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
