"""Unit tests for bilingual KO/EN i18n core and Windows UI language detection."""
from __future__ import annotations

import os
from types import SimpleNamespace
import unittest
from unittest import mock

from elite_access import i18n


class TestI18nCore(unittest.TestCase):
    def setUp(self) -> None:
        self._prev_setting = i18n.get_language_setting()
        i18n.set_language('auto')

    def tearDown(self) -> None:
        i18n.set_language(self._prev_setting)

    def test_detect_windows_language_maps_korean_and_english_langids(self) -> None:
        fake_fn = mock.MagicMock(return_value=0x0412)  # ko-KR
        fake_kernel = SimpleNamespace(GetUserDefaultUILanguage=fake_fn)
        with mock.patch.object(i18n.os, 'name', 'nt'), \
             mock.patch.object(i18n.ctypes, 'windll', SimpleNamespace(kernel32=fake_kernel), create=True):
            self.assertEqual(i18n.detect_windows_language(), 'ko')

            fake_fn.return_value = 0x0409  # en-US
            self.assertEqual(i18n.detect_windows_language(), 'en')

            fake_fn.return_value = 0x0809  # en-GB
            self.assertEqual(i18n.detect_windows_language(), 'en')

            fake_fn.return_value = 0x0407  # de-DE -> fallback en
            self.assertEqual(i18n.detect_windows_language(), 'en')

    def test_current_language_caches_auto_detection_and_guards_signature_setup(self) -> None:
        class _TrackedUiLang:
            def __init__(self, value: int) -> None:
                self.value = value
                self.calls = 0
                self.argtypes_writes = 0
                self.restype_writes = 0
                self._argtypes = None
                self._restype = None

            @property
            def argtypes(self):
                return self._argtypes

            @argtypes.setter
            def argtypes(self, val) -> None:
                self.argtypes_writes += 1
                self._argtypes = val

            @property
            def restype(self):
                return self._restype

            @restype.setter
            def restype(self, val) -> None:
                self.restype_writes += 1
                self._restype = val

            def __call__(self) -> int:
                self.calls += 1
                return self.value

        tracker = _TrackedUiLang(0x0412)
        fake_kernel = SimpleNamespace(GetUserDefaultUILanguage=tracker)
        with mock.patch.object(i18n.os, 'name', 'nt'), \
             mock.patch.object(i18n.ctypes, 'windll', SimpleNamespace(kernel32=fake_kernel), create=True), \
             mock.patch.dict(os.environ, {'ELITE_ACCESS_LANG': ''}, clear=False):
            self.assertEqual(i18n.set_language('auto'), 'ko')
            self.assertEqual((tracker.calls, tracker.argtypes_writes, tracker.restype_writes), (1, 1, 1))

            tracker.value = 0x0409
            # current_language() stays cached until invalidated.
            self.assertEqual(i18n.current_language(), 'ko')
            self.assertEqual(i18n.current_language(), 'ko')
            self.assertEqual(tracker.calls, 1)

            # detect_windows_language() itself remains uncached, and signature is set only once.
            self.assertEqual(i18n.detect_windows_language(), 'en')
            self.assertEqual((tracker.calls, tracker.argtypes_writes, tracker.restype_writes), (2, 1, 1))

            # patch.object on detect_windows_language bypasses cache without polluting it.
            with mock.patch.object(i18n, 'detect_windows_language', return_value='en'):
                self.assertEqual(i18n.current_language(), 'en')
            self.assertEqual(i18n.current_language(), 'ko')
            self.assertEqual(tracker.calls, 2)

            # ELITE_ACCESS_LANG and explicit override take precedence over cached auto language.
            with mock.patch.dict(os.environ, {'ELITE_ACCESS_LANG': 'en'}, clear=False):
                self.assertEqual(i18n.current_language(), 'en')
                with i18n.use_language('ko') as eff:
                    self.assertEqual(eff, 'ko')
                    self.assertEqual(i18n.current_language(), 'ko')
            # Exiting use_language restored 'auto', invalidating the cache for the next lookup.
            self.assertEqual(i18n.current_language(), 'en')
            self.assertEqual(tracker.calls, 3)

            tracker.value = 0x0412
            self.assertEqual(i18n.set_language('auto'), 'ko')
            self.assertEqual(tracker.calls, 4)

    def test_precedence_override_over_env_over_windows(self) -> None:
        with mock.patch.object(i18n, 'detect_windows_language', return_value='en'):
            with mock.patch.dict(os.environ, {'ELITE_ACCESS_LANG': ''}, clear=False):
                self.assertEqual(i18n.current_language(), 'en')
                self.assertEqual(i18n.pick('안녕', 'Hello'), 'Hello')
            with mock.patch.dict(os.environ, {'ELITE_ACCESS_LANG': 'ko'}, clear=False):
                self.assertEqual(i18n.current_language(), 'ko')
                self.assertEqual(i18n.pick('안녕', 'Hello'), '안녕')
                with i18n.use_language('en') as eff:
                    self.assertEqual(eff, 'en')
                    self.assertEqual(i18n.pick('안녕', 'Hello'), 'Hello')
                self.assertEqual(i18n.current_language(), 'ko')

    def test_use_language_restores_previous_state_on_exception(self) -> None:
        i18n.set_language('ko')
        with self.assertRaises(RuntimeError):
            with i18n.use_language('en'):
                self.assertEqual(i18n.current_language(), 'en')
                raise RuntimeError('boom')
        self.assertEqual(i18n.current_language(), 'ko')

    def test_invalid_language_rejected(self) -> None:
        with self.assertRaises(ValueError):
            i18n.set_language('fr')

    def test_formatting_helpers_ko_and_en(self) -> None:
        with i18n.use_language('ko'):
            self.assertEqual(i18n.t('잔여 {n}%', '{n}% remaining', n=42), '잔여 42%')
            self.assertEqual(i18n.position_text(2, 5), '5개 중 2')
            self.assertEqual(i18n.ordinal_text(3), '3번째')
            self.assertEqual(i18n.format_credits(25000), '25,000 크레딧')
            self.assertEqual(i18n.format_tons(1), '1톤')
            self.assertEqual(i18n.format_degrees(1), '1도')
            self.assertEqual(i18n.format_duration_short(65), '1분 5초')
        with i18n.use_language('en'):
            self.assertEqual(i18n.t('잔여 {n}%', '{n}% remaining', n=42), '42% remaining')
            self.assertEqual(i18n.position_text(2, 5), '2 of 5')
            self.assertEqual(i18n.ordinal_text(3), 'item 3')
            self.assertEqual(i18n.format_credits(25000), '25,000 credits')
            self.assertEqual(i18n.format_credits(1), '1 credit')
            self.assertEqual(i18n.format_tons(1), '1 ton')
            self.assertEqual(i18n.format_tons(4), '4 tons')
            self.assertEqual(i18n.format_degrees(1), '1 degree')
            self.assertEqual(i18n.format_degrees(12), '12 degrees')
            self.assertEqual(i18n.format_duration_short(1), '1 second')
            self.assertEqual(i18n.format_duration_short(65), '1 minute 5 seconds')
            self.assertEqual(i18n.format_duration_short(3600), '1 hour')

    def test_format_tons_rounds_float32_values_cleanly_ko_and_en(self) -> None:
        with i18n.use_language('ko'):
            self.assertEqual(i18n.format_tons(15.602652549743652), '15.6톤')
            self.assertEqual(i18n.format_tons(0.3963029980659485), '0.4톤')
            self.assertEqual(i18n.format_tons(0.49000000953674316), '0.49톤')
            self.assertEqual(i18n.format_tons(16.0), '16톤')
            self.assertEqual(i18n.format_tons(1.0), '1톤')
            self.assertEqual(i18n.format_tons(-0.0001), '0톤')
        with i18n.use_language('en'):
            self.assertEqual(i18n.format_tons(15.602652549743652), '15.6 tons')
            self.assertEqual(i18n.format_tons(0.3963029980659485), '0.4 tons')
            self.assertEqual(i18n.format_tons(0.49000000953674316), '0.49 tons')
            self.assertEqual(i18n.format_tons(16.0), '16 tons')
            self.assertEqual(i18n.format_tons(1.0), '1 ton')
            self.assertEqual(i18n.format_tons(-0.0001), '0 tons')

    def test_dashboard_and_launcher_help_bilingual_shortcut_parity(self) -> None:
        from elite_access.dashboard import dashboard_help_text
        from elite_access.dashboard_input import FLIGHT_HOTKEY_MAP
        from elite_access.launcher_controller import shortcut_help_text

        with i18n.use_language('ko'):
            dash_ko = dashboard_help_text()
            lnch_ko = shortcut_help_text()
            for key in FLIGHT_HOTKEY_MAP:
                self.assertIn(f'왼쪽 Alt+{key.upper()}', dash_ko)
                self.assertIn(f'왼쪽 Alt + {key.upper()}', lnch_ko)
        with i18n.use_language('en'):
            dash_en = dashboard_help_text()
            lnch_en = shortcut_help_text()
            for key in FLIGHT_HOTKEY_MAP:
                self.assertIn(f'Left Alt+{key.upper()}', dash_en)
                self.assertIn(f'Left Alt + {key.upper()}', lnch_en)


if __name__ == '__main__':
    unittest.main()
