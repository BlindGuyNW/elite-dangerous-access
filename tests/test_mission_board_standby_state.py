"""Offline regression tests for MissionBoardApp 'Stand by' wait state (#24)."""
from __future__ import annotations

import unittest

from elite_access.i18n import use_language
from elite_access.ui.transitions import TransitionsMixin
from native.scaleform.focus_format import format_ui_focus
from native.scaleform.models import UIFocusSnapshot
from native.scaleform.screens.missions_and_codex import _peek_mission_board_context


class _FakeMenu:
    def __init__(self, children_map: dict[int, list[dict]], text_map: dict[int, str]) -> None:
        self._children = children_map
        self._texts = text_map

    def children(self, node: dict) -> list[dict]:
        return list(self._children.get(node['address'], ()))

    def text(self, node: dict) -> str | None:
        return self._texts.get(node['address'])


class _FakeGraph:
    def __init__(
        self,
        objs: dict[int, dict],
        children_map: dict[int, list[dict]],
        text_map: dict[int, str],
        values: dict[tuple[int, str], object],
    ) -> None:
        self._objs = objs
        self.menu = _FakeMenu(children_map, text_map)
        self._values = values

    def from_display(self, addr: int, _owner_slot: object = None) -> dict | None:
        return self._objs.get(addr)

    def value(self, item: dict, name: str, _kind: str) -> object:
        return self._values.get((item['address'], name))


def _node(addr: int, name: str, *, kind: str = 'container', visible: bool = True) -> dict:
    return {'address': addr, 'name': name, 'kind': kind, 'owner_slot': 1, 'own_visible': visible}


def _snap(texts: tuple[str, ...], *, control_class: str = 'MissionCategoryButton') -> UIFocusSnapshot:
    return UIFocusSnapshot(
        screen_kind='station_service',
        root_class='MissionBoardApp',
        screen_label='Mission Board',
        section_name=None,
        section_label=None,
        popup_label=None,
        control_name='all',
        control_class=control_class,
        texts=texts,
        description=None,
        focused_index=0,
        enabled=True,
        validated=True,
    )


class MissionBoardStandbyStateTests(unittest.TestCase):
    def test_stuck_wait_state_announces_native_stand_by_instead_of_zero_placeholder(self) -> None:
        content = _node(0x10, 'content')
        wait_box = _node(0x11, 'waitContainer')
        stand_by = _node(0x12, 'waitLabel', kind='text')
        panel = _node(0x20, 'newMissionsPanel')
        btn = _node(0x30, 'all')
        graph = _FakeGraph(
            objs={0x10: {'address': 0x10, 'owner_slot': 1}},
            children_map={
                0x10: [panel, wait_box],
                0x11: [stand_by],
                0x20: [btn],
            },
            text_map={0x12: 'Stand by'},
            values={(0x10, '_inWaitState'): True},
        )
        ancestors = ((content, 'components::Content'), (panel, 'components.NewMissionBoard::MissionBoardSelection'))
        for lang in ('ko', 'en'):
            with self.subTest(lang=lang), use_language(lang):
                texts, desc = _peek_mission_board_context(
                    graph, btn, 'MissionCategoryButton', ancestors, ('All', '0', '/0'), 'Active missions 2/20', None,
                )
                self.assertEqual(texts, ('Stand by',))
                self.assertIsNone(desc)
                spoken = format_ui_focus(_snap(texts))
                self.assertIn('Stand by', spoken)
                self.assertNotIn('/0', spoken)

    def test_stuck_wait_state_without_text_node_uses_bilingual_fallback(self) -> None:
        content = _node(0x10, 'content')
        btn = _node(0x30, 'all')
        graph = _FakeGraph(
            objs={0x10: {'address': 0x10, 'owner_slot': 1}},
            children_map={0x10: []},
            text_map={},
            values={(0x10, '_inWaitState'): True},
        )
        ancestors = ((content, 'components::Content'),)
        with use_language('ko'):
            texts_ko, _ = _peek_mission_board_context(
                graph, btn, 'MissionCategoryButton', ancestors, ('All', '0', '/0'), None, None,
            )
            self.assertEqual(texts_ko, ('임무 게시판 불러오는 중',))
        with use_language('en'):
            texts_en, _ = _peek_mission_board_context(
                graph, btn, 'MissionCategoryButton', ancestors, ('All', '0', '/0'), None, None,
            )
            self.assertEqual(texts_en, ('Mission board loading',))

    def test_genuinely_empty_board_keeps_zero_counts(self) -> None:
        content = _node(0x10, 'content')
        btn = _node(0x30, 'all')
        graph = _FakeGraph(
            objs={0x10: {'address': 0x10, 'owner_slot': 1}},
            children_map={0x10: []},
            text_map={},
            values={(0x10, '_inWaitState'): False},
        )
        ancestors = ((content, 'components::Content'),)
        texts, desc = _peek_mission_board_context(
            graph, btn, 'MissionCategoryButton', ancestors, ('All', '0', '/0'), 'Empty', None,
        )
        self.assertEqual(texts, ('All', '0', '/0'))
        self.assertEqual(desc, 'Empty')

    def test_recovery_from_stand_by_triggers_intra_screen_refresh(self) -> None:
        prev = _snap(('Stand by',))
        cur = _snap(('All', '40', '/40'))
        self.assertTrue(
            TransitionsMixin._needs_intra_screen_ui_root_refresh(
                'MissionBoardApp', cur, prev, None, elapsed_since_poll=0.0,
            )
        )


if __name__ == '__main__':
    unittest.main()
