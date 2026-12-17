"""Offline regression tests for Steam/Epic/Standalone Live install discovery and i18n errors."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from elite_access import environment, i18n
from elite_access.process_control import OwnedProcessHandle
from elite_access.runtime_common import verify_executable


def _make_live_install(root: Path, *, with_launcher: bool = True, payload: bytes = b'live-ed') -> tuple[Path, Path]:
    product = root / 'Products' / environment.LIVE_PRODUCT_DIR
    product.mkdir(parents=True, exist_ok=True)
    exe = product / environment.GAME_EXECUTABLE_NAME
    exe.write_bytes(payload)
    launcher = root / environment.LAUNCHER_EXECUTABLE_NAME
    if with_launcher:
        launcher.write_bytes(b'edlaunch')
    return exe.resolve(), launcher.resolve()


def _make_steam_library(lib: Path, install_dir: str = 'Elite Dangerous', build_id: str = '12345') -> tuple[Path, Path]:
    apps = lib / 'steamapps'
    apps.mkdir(parents=True, exist_ok=True)
    (apps / 'appmanifest_359320.acf').write_text(
        f'"AppState"\n{{\n\t"appid"\t"359320"\n\t"installdir"\t"{install_dir}"\n\t"buildid"\t"{build_id}"\n}}\n',
        encoding='utf-8',
    )
    return _make_live_install(apps / 'common' / install_dir, payload=b'steam-live-ed')


def _isolated_discovery(
    *,
    running_games: list[dict] | None = None,
    running_launchers: list[dict] | None = None,
    steam_libs: list[Path] | None = None,
    epic_roots: list[Path] | None = None,
    standard_roots: list[Path] | None = None,
):
    games = list(running_games or [])
    launchers = list(running_launchers or [])

    def _fake_processes(name: str) -> list[dict]:
        if name.casefold() == environment.GAME_EXECUTABLE_NAME.casefold():
            return list(games)
        if name.casefold() == environment.LAUNCHER_EXECUTABLE_NAME.casefold():
            return list(launchers)
        return []

    return (
        patch.object(environment, '_running_processes', side_effect=_fake_processes),
        patch.object(environment, 'steam_libraries', return_value=list(steam_libs or [])),
        patch.object(environment, 'epic_install_roots', return_value=list(epic_roots or [])),
        patch.object(environment, 'standard_non_steam_roots', return_value=list(standard_roots or [])),
    )


class EnvironmentDiscoveryTests(unittest.TestCase):
    def test_discovers_running_epic_game_without_steam(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            epic_root = Path(td) / 'Epic Games' / 'EliteDangerous'
            exe, launcher = _make_live_install(epic_root, payload=b'epic-live-ed')
            p1, p2, p3, p4 = _isolated_discovery(running_games=[{'pid': 9196, 'path': str(exe), 'creation': 1}])
            with p1, p2, p3, p4:
                info = environment.discover_install()
            self.assertEqual(Path(info['install_root']), epic_root.resolve())
            self.assertEqual(Path(info['executable']), exe)
            self.assertEqual(Path(info['launcher']), launcher)
            self.assertIsNone(info['steam_build_id'])

    def test_running_epic_game_takes_precedence_over_installed_steam_copy(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            steam_lib = base / 'SteamLibrary'
            _make_steam_library(steam_lib)
            epic_root = base / 'Epic Games' / 'EliteDangerous'
            epic_exe, epic_launcher = _make_live_install(epic_root, payload=b'epic-dual')
            p1, p2, p3, p4 = _isolated_discovery(
                running_games=[{'pid': 42, 'path': str(epic_exe), 'creation': 1}],
                steam_libs=[steam_lib],
                epic_roots=[epic_root],
            )
            with p1, p2, p3, p4:
                info = environment.discover_install()
            self.assertEqual(Path(info['executable']), epic_exe)
            self.assertEqual(Path(info['launcher']), epic_launcher)

    def test_running_launcher_selects_matching_store_when_dual_installed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            steam_lib = base / 'SteamLibrary'
            _make_steam_library(steam_lib)
            epic_root = base / 'Epic Games' / 'EliteDangerous'
            epic_exe, epic_launcher = _make_live_install(epic_root, payload=b'epic-launcher-active')
            p1, p2, p3, p4 = _isolated_discovery(
                running_launchers=[{'pid': 77, 'path': str(epic_launcher), 'creation': 1}],
                steam_libs=[steam_lib],
                epic_roots=[epic_root],
            )
            with p1, p2, p3, p4:
                info = environment.discover_install()
            self.assertEqual(Path(info['executable']), epic_exe)
            self.assertEqual(Path(info['launcher']), epic_launcher)

    def test_discovers_offline_epic_install_via_manifest_item(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            program_data = base / 'ProgramData'
            manifests = program_data / 'Epic' / 'EpicGamesLauncher' / 'Data' / 'Manifests'
            manifests.mkdir(parents=True)
            epic_root = base / 'Games' / 'EliteDangerous'
            epic_exe, _ = _make_live_install(epic_root, payload=b'epic-manifest')
            (manifests / 'other.item').write_text(
                json.dumps({'DisplayName': 'Some Other Game', 'LaunchExecutable': 'Other.exe', 'InstallLocation': str(base)}),
                encoding='utf-8',
            )
            (manifests / 'corrupt.item').write_text('{not-json', encoding='utf-8')
            (manifests / 'ed.item').write_text(
                json.dumps({
                    'DisplayName': 'Elite Dangerous',
                    'LaunchExecutable': 'EDLaunch.exe',
                    'InstallLocation': str(epic_root),
                }),
                encoding='utf-8',
            )
            with patch.object(environment.os, 'name', 'nt'), \
                 patch.dict(os.environ, {'ProgramData': str(program_data)}, clear=False):
                roots = environment.epic_install_roots()
            self.assertEqual([r.resolve() for r in roots], [epic_root.resolve()])

            p1, p2, _, p4 = _isolated_discovery()
            with p1, p2, p4, \
                 patch.object(environment.os, 'name', 'nt'), \
                 patch.dict(os.environ, {'ProgramData': str(program_data)}, clear=False):
                info = environment.discover_install()
            self.assertEqual(Path(info['executable']), epic_exe)

    def test_discovers_split_standalone_install_and_uses_running_launcher(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            launcher_dir = base / 'Program Files (x86)' / 'Frontier' / 'EDLaunch'
            launcher_dir.mkdir(parents=True)
            launcher = (launcher_dir / environment.LAUNCHER_EXECUTABLE_NAME).resolve()
            launcher.write_bytes(b'standalone-launcher')
            local_root = base / 'LocalAppData' / 'Frontier_Developments'
            exe, _ = _make_live_install(local_root, with_launcher=False, payload=b'standalone-live')
            p1, p2, p3, p4 = _isolated_discovery(
                running_launchers=[{'pid': 88, 'path': str(launcher), 'creation': 1}],
                standard_roots=[local_root],
            )
            with p1, p2, p3, p4:
                info = environment.discover_install()
            self.assertEqual(Path(info['executable']), exe)
            self.assertEqual(Path(info['launcher']), launcher)

    def test_explicit_root_normalizes_subfolders_and_executables(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'CustomED'
            exe, launcher = _make_live_install(root, payload=b'explicit-ed')
            for candidate in (root, root / 'Products', root / 'Products' / environment.LIVE_PRODUCT_DIR, exe, launcher):
                info = environment.discover_install(str(candidate))
                self.assertEqual(Path(info['install_root']), root.resolve())
                self.assertEqual(Path(info['executable']), exe)

    def test_running_legacy_build_raises_clear_localized_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            legacy_dir = Path(td) / 'Epic' / 'Products' / 'elite-dangerous-64'
            legacy_dir.mkdir(parents=True)
            legacy_exe = legacy_dir / environment.GAME_EXECUTABLE_NAME
            legacy_exe.write_bytes(b'legacy')
            p1, p2, p3, p4 = _isolated_discovery(running_games=[{'pid': 9, 'path': str(legacy_exe), 'creation': 1}])
            with p1, p2, p3, p4:
                with i18n.use_language('en'):
                    with self.assertRaises(RuntimeError) as en_ctx:
                        environment.discover_install()
                    self.assertIn('elite-dangerous-64', str(en_ctx.exception))
                    self.assertIn('Live 4.x', str(en_ctx.exception))
                    self.assertTrue(all(ord(ch) < 0xAC00 for ch in str(en_ctx.exception)))

                with i18n.use_language('ko'):
                    with self.assertRaises(RuntimeError) as ko_ctx:
                        environment.discover_install()
                    self.assertIn('Live 4.x', str(ko_ctx.exception))
                    self.assertIn('elite-dangerous-64', str(ko_ctx.exception))

    def test_zero_and_multiple_candidates_emit_localized_errors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            steam_lib = base / 'Steam'
            _make_steam_library(steam_lib)
            epic_root = base / 'Epic'
            _make_live_install(epic_root, payload=b'epic-dup')

            p1, p2, p3, p4 = _isolated_discovery(steam_libs=[steam_lib], standard_roots=[steam_lib / 'steamapps' / 'common' / 'Elite Dangerous'])
            with p1, p2, p3, p4:
                steam_info = environment.discover_install()
            self.assertEqual(steam_info['steam_build_id'], '12345')

            p1, p2, p3, p4 = _isolated_discovery()
            with p1, p2, p3, p4:
                with i18n.use_language('en'):
                    with self.assertRaises(RuntimeError) as zero_en:
                        environment.discover_install()
                    msg = str(zero_en.exception)
                    self.assertIn('Epic', msg)
                    self.assertIn('--install-root', msg)
                    self.assertTrue(all(ord(ch) < 0xAC00 for ch in msg))

                with i18n.use_language('ko'):
                    with self.assertRaises(RuntimeError) as zero_ko:
                        environment.discover_install()
                    self.assertIn('후보 수: 0', str(zero_ko.exception))

            p1, p2, p3, p4 = _isolated_discovery(steam_libs=[steam_lib], epic_roots=[epic_root])
            with p1, p2, p3, p4:
                with i18n.use_language('en'):
                    with self.assertRaises(RuntimeError) as multi_en:
                        environment.discover_install()
                    msg = str(multi_en.exception)
                    self.assertIn('Multiple', msg)
                    self.assertIn('2', msg)
                    self.assertTrue(all(ord(ch) < 0xAC00 for ch in msg))

                with i18n.use_language('ko'):
                    with self.assertRaises(RuntimeError) as multi_ko:
                        environment.discover_install()
                    self.assertIn('후보 수: 2', str(multi_ko.exception))

            steam_exe = steam_lib / 'steamapps' / 'common' / 'Elite Dangerous' / 'Products' / environment.LIVE_PRODUCT_DIR / environment.GAME_EXECUTABLE_NAME
            epic_exe = epic_root / 'Products' / environment.LIVE_PRODUCT_DIR / environment.GAME_EXECUTABLE_NAME
            p1, p2, p3, p4 = _isolated_discovery(running_games=[
                {'pid': 1, 'path': str(steam_exe), 'creation': 1},
                {'pid': 2, 'path': str(epic_exe), 'creation': 1},
            ])
            with p1, p2, p3, p4, i18n.use_language('en'):
                with self.assertRaises(RuntimeError) as run_multi_en:
                    environment.discover_install()
                self.assertIn('Multiple running', str(run_multi_en.exception))

            with i18n.use_language('en'):
                with self.assertRaises(RuntimeError) as bad_en:
                    environment.discover_install(str(base / 'does-not-exist'))
                self.assertIn('specified path', str(bad_en.exception))
                self.assertTrue(all(ord(ch) < 0xAC00 for ch in str(bad_en.exception)))

    def test_verify_executable_and_attach_readonly_errors_are_localized(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / 'EliteDangerous64.exe'
            exe.write_bytes(b'abc')
            with i18n.use_language('en'):
                with self.assertRaises(RuntimeError) as hash_err:
                    verify_executable(exe, '0' * 64)
                self.assertTrue(all(ord(ch) < 0xAC00 for ch in str(hash_err.exception)))

                with self.assertRaises(ValueError) as path_err:
                    OwnedProcessHandle.attach_readonly(
                        {'pid': 99999, 'creation': 1, 'path': str(exe)},
                        expected_executable=str(Path(td) / 'Other.exe'),
                    )
                self.assertIn('does not match', str(path_err.exception))
                self.assertTrue(all(ord(ch) < 0xAC00 for ch in str(path_err.exception)))

            with i18n.use_language('ko'):
                with self.assertRaises(ValueError) as path_err_ko:
                    OwnedProcessHandle.attach_readonly(
                        {'pid': 99999, 'creation': 1, 'path': str(exe)},
                        expected_executable=str(Path(td) / 'Other.exe'),
                    )
                self.assertIn('일치하지 않습니다', str(path_err_ko.exception))


if __name__ == '__main__':
    unittest.main()
