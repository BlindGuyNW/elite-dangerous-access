"""Producer-side late card reads against owned, invented byte fixtures."""
import struct
import unittest

from native.test_help_menu_probe import HelpMemory
from native.test_home_discovery import HomeMemory
from native.current_menu_probe import Limits
from native.home_discovery import HomeDiscoveryPacket
from native.late_text_probe import read_late_text
from native.menu_discovery import DiscoveryPacket, TEXT_COLLECTION_CONTRACT
from native.menu_watch_probe import WatchReads


def qword(memory, address):
    return struct.unpack_from('<Q', memory.data, address)[0]


def text_body(memory, display):
    view_slot = display + 0xe0
    view = qword(memory, view_slot)
    document = qword(memory, view + 0x10)
    array = qword(memory, document + 0x18)
    paragraph = qword(memory, array)
    return view_slot, view + 0x10, document + 0x18, array, paragraph, qword(memory, paragraph)


def prepare(memory, packet_type, *, defer_text=True):
    memory.begin(3000, 15000)
    io = WatchReads(memory, Limits(max_requests=3000, max_seconds=15))
    io.pending_late_texts = []
    io.pending_text_validators = []
    packet = packet_type(io, memory.module_base)
    menu = packet.collect_current_chain(packet.menu.chain(memory.activity), defer_text=defer_text)
    return packet, io, menu


def resolve(io):
    # The registered builder uses this same target tuple and late-text reader.
    for packet, item, target, field in io.pending_late_texts:
        proof = read_late_text(packet, item, io=io)
        target[field] = proof['text']
        target[field + '_state'] = 'observed_text_pending_native_end'
        target[field + '_late_observation'] = proof
    for validate in io.pending_text_validators:
        validate()


class DeferredMenuTextTests(unittest.TestCase):
    def assert_source(self, row, field, field_name):
        source = row[field + '_source']
        skin_link, text_link = source['named_path']
        self.assertEqual([skin_link['via'], text_link['via']], ['_skin', field_name])
        self.assertEqual(text_link['instance'], row[field + '_instance'])
        self.assertEqual(source['text_field'], row[field + '_instance'])
        self.assertEqual(source['display_path_to_root'], row[field + '_to_root'])
        owner = row
        for link in (skin_link, text_link):
            instance, binding = link['instance'], link['binding']
            self.assertEqual(binding['type'], 'reference_wrapper')
            self.assertEqual(binding['value'], instance['as3'])
            self.assertEqual(int(instance['owner_slot'], 16),
                             int(owner['as3'], 16) + int(binding['offset'], 16))
            owner = instance

    def test_home_first_reads_current_replaced_body_and_keeps_all_rows(self):
        memory = HomeMemory(2)
        old_body = text_body(memory, memory.label_nodes[0])
        packet, io, menu = prepare(memory, HomeDiscoveryPacket)
        home = packet.artifacts['home-summary.json']
        self.assertEqual(menu['text_collection_contract'], TEXT_COLLECTION_CONTRACT)
        self.assertEqual(home['text_collection_contract'], TEXT_COLLECTION_CONTRACT)
        self.assertEqual([row['label'] for row in home['controls']], [None, None])
        self.assert_source(home['controls'][0], 'label', 'labelField')
        io.recheck()
        self.assertTrue(set(old_body).isdisjoint(key[0] for key in io.saved))
        old_metadata = dict(io.saved)
        memory.set_text(memory.label_nodes[0], 'Current Home label')
        resolve(io)
        self.assertEqual([row['label'] for row in home['controls']], ['Current Home label', 'Social'])
        self.assertIs(menu['focused_candidate'], home['controls'][0])
        self.assertEqual(menu['focused_candidate']['label'], 'Current Home label')
        proof = home['controls'][0]['label_late_observation']
        self.assertEqual(proof['native_packet_id'], memory.packet_id)
        self.assertTrue(proof['dependency_rechecks_complete'])
        self.assertEqual(int(proof['text_identity']['paragraphs'][0]['buffer'], 16),
                         text_body(memory, memory.label_nodes[0])[-1])
        self.assertTrue(all(io.saved[key] == raw for key, raw in old_metadata.items()))
        self.assertNotIn(old_body[-1], (key[0] for key in io.saved))

    def test_horizontal_keeps_late_description_absence_and_label_mirrors(self):
        memory = HelpMemory(2)
        skin = memory.skins[0]
        traits = memory.make_traits('skins::HMenuGlowButtonSkin',
                                   [('labelField', 3, 0x240), ('descriptionField', 3, 0x248)])
        memory.pack(int(skin['as3'], 16) + 0x28, '<Q', traits)
        description_display = memory.node(kind='text')
        description = memory.attach(description_display, memory.basic_t, text=True)
        memory.link(skin, 0x248, description)
        padding = qword(memory, memory.label_nodes[0] + 0x38)
        memory.set_children(padding, [memory.label_nodes[0], description_display])
        memory.set_text(description_display, 'Original description')
        old_description = text_body(memory, description_display)
        packet, io, menu = prepare(memory, DiscoveryPacket)
        renderer = packet.artifacts['renderer-summary.json']
        skin_rows = packet.artifacts['skin-summary.json']['controls']
        first, second = renderer['controls']
        self.assertEqual(menu['text_collection_contract'], TEXT_COLLECTION_CONTRACT)
        self.assertEqual(renderer['text_collection_contract'], TEXT_COLLECTION_CONTRACT)
        self.assert_source(first, 'label', 'labelField')
        self.assert_source(first, 'description', 'descriptionField')
        self.assertIsNone(first['description'])
        self.assertEqual(second['description_state'], 'absent')
        self.assertIsNone(second['description_instance'])
        self.assertNotIn('description_source', second)
        self.assertEqual(len(io.pending_late_texts), 3)
        io.recheck()
        self.assertTrue(set(old_description).isdisjoint(key[0] for key in io.saved))
        memory.set_text(description_display, 'Current description')
        memory.set_text(memory.label_nodes[0], 'Current card')
        resolve(io)
        self.assertEqual(first['description'], 'Current description')
        self.assertEqual(first['description_late_observation']['text'], first['description'])
        self.assertEqual(first['label'], 'Current card')
        self.assertEqual(renderer['texts'][0]['text'], first['label'])
        self.assertEqual(skin_rows[0]['texts'][0]['text'], first['label'])
        self.assertIsNone(second['description'])
        self.assertNotIn('description_late_observation', second)

    def test_late_buffer_change_never_sets_first_row_or_mirror(self):
        memory = HelpMemory(1)
        packet, io, _ = prepare(memory, DiscoveryPacket)
        io.recheck()
        buffer = text_body(memory, memory.label_nodes[0])[-1]
        before = memory.read

        def change_after_collection(*request):
            if request[0] == buffer and io.phase == 'late_text_recheck':
                memory.pack(buffer, '<H', ord('X'))
            return before(*request)

        memory.read = change_after_collection
        with self.assertRaisesRegex(ValueError, 'packet_value_changed'):
            resolve(io)
        renderer = packet.artifacts['renderer-summary.json']
        row = renderer['controls'][0]
        self.assertIsNone(row['label'])
        self.assertNotIn('label_late_observation', row)
        self.assertIsNone(renderer['texts'][0]['text'])
        self.assertIsNotNone(memory.packet_id)

    def test_legacy_default_keeps_eager_labels_without_new_proof(self):
        for memory, packet_type, artifact, text in (
            (HomeMemory(1), HomeDiscoveryPacket, 'home-summary.json', 'Continue'),
            (HelpMemory(1), DiscoveryPacket, 'renderer-summary.json', 'Report Issue'),
        ):
            with self.subTest(text=text):
                memory.begin(3000, 15000)
                io = WatchReads(memory, Limits())
                packet = packet_type(io, memory.module_base)
                menu = packet.collect_current_chain(packet.menu.chain(memory.activity))
                row = packet.artifacts[artifact]['controls'][0]
                self.assertEqual(row['label'], text)
                self.assertNotIn('text_collection_contract', menu)
                self.assertNotIn('label_late_observation', row)


if __name__ == '__main__':
    unittest.main()
