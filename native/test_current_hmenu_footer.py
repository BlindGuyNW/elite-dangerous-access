"""Live-reader contracts for moving between retained cards and their footer."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from elite_access.product_provider import ProductContext
from native import current_hmenu_read as hmenu
from native.current_hmenu_footer import SCOPE as FOOTER_SCOPE
from native.current_menu_content import CurrentContent, PreparedCurrentMenu, VISIBLE_SCOPE, _Project
from native.current_menu_probe import Limits, number
from native.menu_discovery import DiscoveryPacket

from native.test_current_hmenu_read import CardMemory
from native.test_horizontal_back import BackMemory


class FooterMemory(BackMemory):
    begin = CardMemory.begin
    end = CardMemory.end
    end_retry = end

    def __init__(self):
        super().__init__(hmenu.PANEL_CLASS)
        self.closed = self.connection_failed = False
        self.named = self.alloc(16)
        anchor = self.alloc(8)
        self.pack(anchor, '<Q', self.named)
        focus_key = (self.named, 8, anchor, self.named, 16)
        traits = self.make_traits(hmenu.SKIN_CLASS, [('labelField', 3, 0x240), ('descriptionField', 3, 0x248)])
        self.pack(number(self.skins[0]['as3']) + 0x28, '<Q', traits)
        description = self.attach(self.node(kind='text'), self.basic_t, text=True)
        self.link(self.skins[0], 0x248, description)
        self.set_children(number(self.skins[0]['display']), [self.label_nodes[0], number(description['display'])])
        self.set_text(number(description['display']), 'Card description')
        self.select_card()
        chain = self.plan.panel['chain']
        cold = SimpleNamespace(read=self.read, limits=Limits(), pending_late_texts=[], pending_text_validators=[])
        graph = DiscoveryPacket(cold, self.module_base)
        graph.collect_current_chain(chain, defer_text=True)
        panel = graph.artifacts['panel-summary.json']
        renderer = graph.artifacts['renderer-summary.json']
        scene = (*tuple(hmenu._identity(panel[key]) for key in hmenu.SCENE),
                 hmenu._identity(panel['panels'][0]), hmenu._identity(renderer['nodes'][1]),
                 (number(self.renderer_info['as3']), self.renderer_d))
        vector = {key: number(renderer['logical_renderer_vector'][key]) for key in ('address', 'owner_slot', 'data')}
        rows = tuple(_Project.item(row, wanted=hmenu.ROW_CLASS) for row in renderer['controls'])
        root = _Project.item(panel['root_app'])
        content = CurrentContent('menu:cards', 'control:card', role='button', label='Report Issue',
                                 focused=True, position=1, count=1, position_scope=VISIBLE_SCOPE)
        baseline = PreparedCurrentMenu(content, 'cards', 'card', hmenu.SCOPE, (('description', 'Card description'),))
        fence = SimpleNamespace(baseline_packet_id=self.command_id, retired=False, _hmenu_dispatch_record=None)
        route = SimpleNamespace(check=lambda io: None)
        shared = {'visible_vector': vector, 'focus_manager': {}, 'input_scope': {}, 'conditional_route': {}}
        self.program = hmenu.HMenuReadProgram(route, baseline, self, fence, chain,
            hmenu._Catalogs(tuple(graph.current_catalogs.values())), scene, rows, vector, focus_key, root, {}, shared)
        self.context = ProductContext.current(self.build_id, 'fixture-footer', 1, self.game)
        self.requests.clear()

    def select_card(self):
        self.pack(number(self.menu_info['as3']) + 0x231, '<B', 1)
        self.pack(number(self.button['as3']) + 0x19a, '<B', 0)
        self.pack(self.named, '<Q', number(self.rows[0]['as3']))

    def select_footer(self):
        self.pack(number(self.menu_info['as3']) + 0x231, '<B', 0)
        self.pack(number(self.button['as3']) + 0x19a, '<B', 1)
        self.pack(self.named, '<Q', number(self.button['as3']))

    def refresh(self, *, emit=lambda _: None):
        with patch.object(hmenu, '_require_unique_main_menu', return_value=None):
            return hmenu.read_current_hmenu(self.program, self, context=self.context, guard=lambda: None, emit=emit)


class CurrentHMenuFooterTests(unittest.TestCase):
    def test_card_footer_card_uses_the_same_program_and_one_end_per_move(self):
        memory = FooterMemory()
        memory.select_footer()
        result, proof = memory.refresh()
        self.assertEqual(result.scope, FOOTER_SCOPE)
        self.assertEqual(result.content.label, 'First footer')
        self.assertIsNone(result.content.position)
        self.assertIsNone(result.content.local_enabled)
        self.assertEqual(result.context_texts, ())
        self.assertEqual(proof['focus_branch'], 'footer')
        self.assertTrue(proof['packet_end']['validated'])
        self.assertGreater(proof['packet_end']['commands'], 0)
        self.assertIsNone(memory.packet_id)
        memory.select_card()
        card, proof = memory.refresh()
        self.assertEqual(card.scope, hmenu.SCOPE)
        self.assertEqual(card.content.label, 'Report Issue')
        self.assertEqual(card.context_texts, (('description', 'Card description'),))
        self.assertTrue(proof['packet_end']['validated'])

    def test_footer_rejects_named_card_or_missing_footer_focus(self):
        for decoy in ('named', 'focus'):
            with self.subTest(decoy=decoy):
                memory = FooterMemory()
                memory.select_footer()
                if decoy == 'named':
                    memory.pack(memory.named, '<Q', number(memory.rows[0]['as3']))
                else:
                    memory.pack(number(memory.button['as3']) + 0x19a, '<B', 0)
                with self.assertRaises(ValueError):
                    memory.refresh()
                self.assertIsNone(memory.packet_id)

    def test_footer_rechecks_focus_after_label_and_requires_native_end(self):
        for failure in ('late_focus', 'end'):
            with self.subTest(failure=failure):
                memory = FooterMemory()
                memory.select_footer()
                memory.end_failure = failure == 'end'

                def emit(row):
                    if failure == 'late_focus' and row.get('phase') == 'hmenu_final_selection':
                        memory.pack(memory.named, '<Q', number(memory.rows[0]['as3']))

                with self.assertRaises(ValueError):
                    memory.refresh(emit=emit)
                self.assertIsNone(memory.packet_id)
