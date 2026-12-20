"""Offline regression tests for MissionDepotButton paired counts and slider deduplication (#25)."""
from __future__ import annotations

import unittest

from elite_access.i18n import use_language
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
        refs: dict[tuple[int, str], dict],
        values: dict[tuple[int, str], object],
        children_map: dict[int, list[dict]] | None = None,
        text_map: dict[int, str] | None = None,
    ) -> None:
        self._objs = objs
        self._refs = refs
        self._values = values
        self.nodes = {addr: {'address': addr, 'name': obj.get('name', ''), 'owner_slot': 1, 'own_visible': True} for addr, obj in objs.items()}
        self.menu = _FakeMenu(children_map or {}, text_map or {})

    def from_display(self, addr: int, _owner_slot: object = None) -> dict | None:
        return self._objs.get(addr)

    def reference(self, item: dict, name: str, **_kwargs: object) -> dict | None:
        return self._refs.get((item['address'], name))

    def value(self, item: dict, name: str, _kind: str) -> object:
        return self._values.get((item['address'], name))


def _node(addr: int, name: str, *, kind: str = 'container') -> dict:
    return {'address': addr, 'name': name, 'kind': kind, 'owner_slot': 1, 'own_visible': True}


class MissionDepotReadingTests(unittest.TestCase):
    def test_delivery_button_uses_as3_slots_instead_of_detached_corrupt_numbers(self) -> None:
        mdb = _node(0x10, 'mainButton')
        stepper = _node(0x20, '_stepper')
        graph = _FakeGraph(
            objs={
                0x10: {'address': 0x10, 'owner_slot': 1, 'name': 'mainButton'},
                0x20: {'address': 0x20, 'owner_slot': 1, 'display': 0x20, 'name': '_stepper'},
            },
            refs={(0x10, '_stepper'): {'address': 0x20, 'owner_slot': 1, 'display': 0x20, 'name': '_stepper'}},
            values={
                (0x10, '_baseTitle'): 'Deliver Items',
                (0x10, '_baseDescription'): 'Hand in mission cargo.',
                (0x10, '_pickUp'): False,
                (0x10, '_itemsInCargo'): 3.0,
                (0x10, '_maxDeliveryItems'): 3.0,
                (0x20, '_currValue'): 2.0,
                (0x20, '_maxValue'): 3.0,
            },
        )
        corrupt_dom = ('Deliver Items', 'Items Delivering', 'Items Remaining in cargo', '23', '7/', '27')
        with use_language('en'):
            txts, desc = _peek_mission_board_context(graph, mdb, 'MissionDepotButton', (), corrupt_dom, None, None)
            self.assertEqual(txts, ('Deliver Items', 'Items Delivering 2 / 3', 'Items Remaining in Cargo 3'))
            self.assertEqual(desc, 'Hand in mission cargo.')
            for bad in ('23', '7/', '27'):
                self.assertNotIn(bad, txts)
        with use_language('ko'):
            txts_ko, _ = _peek_mission_board_context(graph, mdb, 'MissionDepotButton', (), corrupt_dom, None, None)
            self.assertEqual(txts_ko, ('Deliver Items', '납품 수량 2 / 3', '화물칸 잔여 3'))

    def test_pickup_button_pairs_collecting_depot_and_cargo_space(self) -> None:
        mdb = _node(0x10, 'mainButton')
        graph = _FakeGraph(
            objs={
                0x10: {'address': 0x10, 'owner_slot': 1, 'name': 'mainButton'},
                0x20: {'address': 0x20, 'owner_slot': 1, 'display': 0x20, 'name': '_stepper'},
            },
            refs={(0x10, '_stepper'): {'address': 0x20, 'owner_slot': 1, 'display': 0x20, 'name': '_stepper'}},
            values={
                (0x10, '_baseTitle'): 'Collect Items',
                (0x10, '_pickUp'): True,
                (0x10, '_itemsInDepot'): 10.0,
                (0x10, '_cargoSpace'): 16.0,
                (0x20, '_currValue'): 4.0,
                (0x20, '_maxValue'): 10.0,
            },
        )
        with use_language('en'):
            txts, _ = _peek_mission_board_context(graph, mdb, 'MissionDepotButton', (), ('Collect Items',), None, None)
            self.assertEqual(txts, ('Collect Items', 'Items Collecting 4 / 10', 'Items in Depot 10', 'Cargo Space 16'))
        with use_language('ko'):
            txts_ko, _ = _peek_mission_board_context(graph, mdb, 'MissionDepotButton', (), ('Collect Items',), None, None)
            self.assertEqual(txts_ko, ('Collect Items', '수령 수량 4 / 10', '창고 잔여 10', '남은 화물칸 16'))

    def test_delivery_button_fails_closed_when_as3_numbers_missing(self) -> None:
        mdb = _node(0x10, 'mainButton')
        graph = _FakeGraph(
            objs={0x10: {'address': 0x10, 'owner_slot': 1, 'name': 'mainButton'}},
            refs={},
            values={},
        )
        dom = ('Deliver Items', '3')
        txts, desc = _peek_mission_board_context(graph, mdb, 'MissionDepotButton', (), dom, 'desc', None)
        self.assertEqual(txts, dom)
        self.assertEqual(desc, 'desc')

    def test_confirm_button_deduplicates_stale_ratio_and_cancel_skips_stepper(self) -> None:
        mdb = _node(0x10, 'mainButton')
        confirm = _node(0x30, 'selectButton')
        cancel = _node(0x31, 'cancel')
        graph = _FakeGraph(
            objs={
                0x10: {'address': 0x10, 'owner_slot': 1, 'name': 'mainButton'},
                0x20: {'address': 0x20, 'owner_slot': 1, 'display': 0x20, 'name': '_stepper'},
            },
            refs={(0x10, '_stepper'): {'address': 0x20, 'owner_slot': 1, 'display': 0x20, 'name': '_stepper'}},
            values={
                (0x10, '_baseTitle'): 'Deliver Items',
                (0x20, '_currValue'): 2.0,
                (0x20, '_maxValue'): 3.0,
            },
        )
        ancestors = ((mdb, 'components.NewMissionBoard.components::MissionDepotButton'),)
        txts, _ = _peek_mission_board_context(
            graph, confirm, 'Button', ancestors, ('Confirm', '1.0/3.0'), None, None,
        )
        self.assertEqual(txts, ('Confirm', '2 / 3'))
        self.assertNotIn('1.0/3.0', txts)

        cancel_txts, _ = _peek_mission_board_context(
            graph, cancel, 'Button', ancestors, ('Cancel',), None, None,
        )
        self.assertEqual(cancel_txts, ('Cancel',))


if __name__ == '__main__':
    unittest.main()
