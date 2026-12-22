"""Offline regression tests for stripping raw [StoreNew] and Scaleform icon tokens."""
from __future__ import annotations

import unittest

from elite_access.i18n import use_language
from native.scaleform.focus_format import (
    _order_and_clean_texts,
    _sanitize_scaleform_text,
    format_ui_focus,
)
from native.scaleform.models import UIFocusSnapshot


class MainMenuStorePlaceholderTests(unittest.TestCase):
    def test_store_new_token_stripped_from_button_and_speech_ko_and_en(self) -> None:
        for lang, expected_screen in (('ko', 'Main Menu'), ('en', 'Main Menu')):
            with self.subTest(lang=lang), use_language(lang):
                texts, desc = _order_and_clean_texts([
                    ('label', 'Store'),
                    ('badge', '[StoreNew]'),
                ])
                self.assertEqual(texts, ('Store',))
                self.assertIsNone(desc)
                snap = UIFocusSnapshot(
                    screen_kind='main_menu',
                    root_class='MainMenuApp',
                    screen_label=expected_screen,
                    section_name=None,
                    section_label=None,
                    popup_label=None,
                    control_name='store',
                    control_class='components.itemRenderers::HomeButton',
                    texts=texts,
                    description=desc,
                    focused_index=None,
                    enabled=True,
                    validated=True,
                )
                spoken = format_ui_focus(snap)
                self.assertIn('Store', spoken)
                self.assertNotIn('[StoreNew]', spoken)
                self.assertNotIn('StoreNew', spoken)

    def test_inline_store_new_and_gamepad_tokens_stripped(self) -> None:
        self.assertEqual(_sanitize_scaleform_text('Store [StoreNew]'), 'Store')
        self.assertIsNone(_sanitize_scaleform_text('[StoreNew]'))
        self.assertEqual(_sanitize_scaleform_text('Confirm [xb1A]'), 'Confirm')
        self.assertEqual(_sanitize_scaleform_text('Back [ps4Cross]'), 'Back')
        self.assertEqual(_sanitize_scaleform_text('Up [x360PadU]'), 'Up')
        self.assertEqual(_sanitize_scaleform_text('Fire [x52b1]'), 'Fire')
        self.assertEqual(_sanitize_scaleform_text('Menu [hts4Options]'), 'Menu')

    def test_legitimate_bracketed_labels_preserved(self) -> None:
        for sample in ('[Wing]', '[System]', '[SOLO]', '[CR]', '[2/3]', '[McTest]'):
            with self.subTest(sample=sample):
                self.assertEqual(_sanitize_scaleform_text(sample), sample)


if __name__ == '__main__':
    unittest.main()
