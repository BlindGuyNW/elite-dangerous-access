"""Pure original callback decoding boundaries, no process handles."""
import struct
import unittest

from native.abc_input_instructions import decode_input_instructions, read_input_instruction_symbols
from native.test_abc_original_body import ABCMemory


class InputInstructionsTests(unittest.TestCase):
    def test_signed_operand_and_current_control_flow(self):
        rows = decode_input_instructions(b'\xd0\x30\xd1\x12\x03\0\0\x24\xff\x29\x47')
        self.assertEqual(rows[3]['target'], rows[-1]['offset'])
        self.assertEqual(rows[4]['operands'], [-1])

    def test_truncation_unknown_branch_middle_and_limit_rejected(self):
        for code in (b'\x24', b'\x66\x80', b'\x1b', b'\x10\xff\xff\xff\x47', b'\x10\xff\xff'):
            with self.subTest(code=code), self.assertRaises(ValueError):
                decode_input_instructions(code)
        with self.assertRaisesRegex(ValueError, 'limit_exceeded'):
            decode_input_instructions(b'\xd0\x47', max_instructions=1)

    def test_current_names_and_namespace_are_not_execution_proof(self):
        memory = ABCMemory()
        view = memory.view()
        result = read_input_instruction_symbols(view, view.method(6))
        self.assertEqual(result['multinames']['1']['string']['text'], '_data')
        self.assertEqual(result['multinames']['3']['original_namespace']['uri_text'], '')
        self.assertFalse(result['execution_verified'])
        self.assertFalse(result['property_lookup_verified'])
        self.assertFalse(result['product_eligible'])

    def test_late_bound_multiname_keeps_raw_unknown_and_empty_string_is_valid(self):
        memory = ABCMemory()
        memory.pack(memory.multinames + 16, '<4I', 1, 0xffffffff, 0, 7)
        record = struct.unpack_from('<Q', memory.data, memory.strings + 8)[0]
        memory.data[record] = 0
        view = memory.view()
        result = read_input_instruction_symbols(view, {'header': {'code_length': 6},
            'code_hex': 'd066012c0147'})
        self.assertEqual(result['multinames']['1']['state'], 'raw_multiname_unknown')
        self.assertNotIn('string', result['multinames']['1'])
        self.assertEqual(result['strings']['1']['text'], '')


if __name__ == '__main__':
    unittest.main()
