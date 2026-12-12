"""Byte fixtures only: these tests never open or read a game process."""
import unittest

from native.as3_catalog import BUILD_ID
from native.as3_probe import probe_control
from native.test_as3_catalog import MemoryFixture


class ProbeTests(unittest.TestCase):
    def fixture(self):
        memory = MemoryFixture()
        module, display, display_owner = 0x140000000, 0xa000, 0x900
        interface = display + 0x140
        memory.pack(display_owner, '<Q', display)
        memory.pack(display, '<Q', module + 0x04e9d4c8)
        memory.pack(display + 0x6d, '<B', 0x50)
        memory.pack(interface, '<4Q', module + 0x04ea15a0, memory.instance, 0, display)
        memory.pack(memory.instance + 0x88, '<Q', display)
        memory.pack(memory.traits, '<Q', module + 0x04eaa570)
        memory.pack(memory.traits + 0xd8, '<2Q', 0x9000, 0x6100)
        memory.pack(0x9038, '<Q', 0x6140)
        memory.slot(0x7000, 0x6100, 0x8100, 'HomeButton', 9, 0)
        memory.slot(0x7040, 0x6140, 0x8140, 'example.ui', 9, 0)
        control = dict(display=hex(display), owner_slot=hex(display_owner),
                       as3=hex(memory.instance), as3_owner_slot=hex(interface + 8),
                       traits=hex(memory.traits))
        return memory, module, control

    def test_qualified_class_and_methods_preserve_unknown_semantics(self):
        memory, module, control = self.fixture()
        result = probe_control(memory.read, build_id=BUILD_ID, module_base=module,
                               control=control, method_containers={0x2028})
        self.assertEqual(result['class']['qualified_name'], 'example.ui::HomeButton')
        self.assertEqual(result['catalog']['containers'][0]['slots'][1]['storage'], 'getter')
        self.assertTrue(result['bridge_rechecked'])
        self.assertFalse(result['active_scene_verified'])
        self.assertIsNone(result['activation_guard'])
        self.assertIsNone(result['role'])
        with self.assertRaisesRegex(ValueError, 'requested_method_container_not_in_owner_chain'):
            probe_control(memory.read, build_id=BUILD_ID, module_base=module,
                          control=control, method_containers={0x9999})

    def test_tagged_instance_and_strong_pointer_precedence(self):
        memory, module, control = self.fixture()
        interface = int(control['as3_owner_slot'], 0) - 8
        memory.pack(interface + 8, '<2Q', 0x7000, memory.instance | 1)
        control['as3_owner_slot'] = hex(interface + 16)
        result = probe_control(memory.read, build_id=BUILD_ID, module_base=module, control=control)
        self.assertEqual(result['as3'], hex(memory.instance))
        memory.pack(memory.instance + 0x88, '<Q', 0x9999)
        with self.assertRaisesRegex(ValueError, 'instance_traits_or_backlink_changed'):
            probe_control(memory.read, build_id=BUILD_ID, module_base=module, control=control)

    def test_rejects_stale_owner_and_changed_bridge(self):
        memory, module, control = self.fixture()
        memory.pack(int(control['owner_slot'], 0), '<Q', 0)
        with self.assertRaisesRegex(RuntimeError, 'owner_anchor_mismatch'):
            probe_control(memory.read, build_id=BUILD_ID, module_base=module, control=control)
        memory, module, control = self.fixture()
        original, count = memory.read, 0

        def changing(address, size, *owner):
            nonlocal count
            if address == 0xa140:
                count += 1
                if count == 2:
                    memory.pack(0xa158, '<Q', 0x9999)
            return original(address, size, *owner)

        with self.assertRaisesRegex(ValueError, 'bridge_type_or_backlink_changed'):
            probe_control(changing, build_id=BUILD_ID, module_base=module, control=control)


if __name__ == '__main__':
    unittest.main()
