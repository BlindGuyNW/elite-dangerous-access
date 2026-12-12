import unittest
from native.abc_input_instructions import decode_input_instructions as decode
from native.abc_original_body import OriginalABCError

class DecoderTests(unittest.TestCase):
    def test_callsuper_two_operands(self):
        r=decode(bytes.fromhex('4581020347'))
        self.assertEqual((r[0]['name'],r[0]['operands']),('callsuper',[257,3]))
    def test_switch_offsets_are_from_opcode(self):
        r=decode(bytes.fromhex('021bffffff0000000047'))
        self.assertEqual(r[1]['default_target'],0)
        self.assertEqual(r[1]['case_targets'],[1])
    def test_switch_truncated(self):
        for code in ('1b00','1b00000000','1b00000001000000'):
            with self.subTest(code=code), self.assertRaises(OriginalABCError): decode(bytes.fromhex(code))
    def test_switch_limit(self):
        with self.assertRaisesRegex(OriginalABCError,'input_switch_case_limit_exceeded'):
            decode(bytes.fromhex('1b0000008104'))
    def test_switch_invalid_boundary(self):
        with self.assertRaisesRegex(OriginalABCError,'input_branch_not_instruction_boundary'):
            decode(bytes.fromhex('1b0100000000000047'))
    def test_unsupported_stays_rejected(self):
        with self.assertRaisesRegex(OriginalABCError,'input_opcode_unsupported'):
            decode(b'\xff')
    def test_instruction_limit(self):
        with self.assertRaisesRegex(OriginalABCError,'input_instruction_limit_exceeded'):
            decode(b'\x02\x47',max_instructions=1)
    def test_kill_and_istypelate(self):
        self.assertEqual([r['name'] for r in decode(bytes.fromhex('0801b347'))],['kill','istypelate','returnvoid'])

if __name__=='__main__': unittest.main(verbosity=2)

