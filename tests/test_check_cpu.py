import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_cpu import CASES, ROM_HEADER, ROM_SIZE, ROUTES, Case, build_case, rrr_word

ORIGINAL = """const ROM_SIZE: i64 = 17;
program: [u32; ROM_SIZE] = [
    encode_movi(0u8, 10u16),
    encode_movi(0u8, 20u16),
];
cycles = cycles + 1;
"""

class CpuRegressionTests(unittest.TestCase):
    def test_cases_are_distinct(self):
        self.assertEqual(len(ROUTES), 4)
        self.assertEqual(len({case.name for case in CASES}), len(CASES))
        self.assertEqual([case.expected for case in CASES], [
            "20\n10\n12\n", "call target out of range\n",
            "stack overflow\n", "stack underflow\n",
            "return address out of range\n",
            "2\n14\n12\n0\n10\n",
            "3\n4\n4294967289\n7\n4294967295\n10\n4294967294\n",
            "2\n11\n2\n",
            "4294967295\nfalse\ntrue\n0\ntrue\ntrue\n2\nfalse\nfalse\n0\ntrue\nfalse\n",
        ])

    def test_only_expected_rom_instruction_changes(self):
        self.assertEqual(build_case(ORIGINAL, CASES[0]), ORIGINAL)
        self.assertIn("encode_call(17u16),", build_case(ORIGINAL, CASES[1]))
        self.assertIn("encode_call(0u16),", build_case(ORIGINAL, CASES[2]))
        self.assertIn("encode_ret(),", build_case(ORIGINAL, CASES[3]))
        bad_ret = build_case(ORIGINAL, CASES[4])
        self.assertIn("encode_movi(0u8, 17u16),", bad_ret)
        self.assertIn("encode_jmp(13u16),", bad_ret)

    def test_custom_rom_replaces_demo_and_pads_with_halt(self):
        for case in CASES[5:]:
            with self.subTest(case=case.name):
                source = build_case(ORIGINAL, case)
                body = source.split(ROM_HEADER)[1].split("];")[0]
                words = [line.strip() for line in body.splitlines() if line.strip()]
                self.assertEqual(len(words), ROM_SIZE)
                self.assertEqual(words[-1], "encode_halt(),")
                self.assertNotIn("encode_movi(0u8, 20u16),", words)
                self.assertEqual("print(machine.cpu.pc)" in source,
                                 case.name == "high_bits_and_carry")
                self.assertEqual("print(machine.cpu.zero)" in source,
                                 case.name == "wrapping_flags")

    def test_raw_instruction_byte_order(self):
        self.assertEqual(rrr_word(13, 8, 1, 255), f"{0x0D0801FF}u32")

    def test_custom_rom_needs_a_closing_bracket_and_room_for_halt(self):
        with self.assertRaises(ValueError):
            build_case(ORIGINAL.replace("];", ""), CASES[5])
        with self.assertRaises(ValueError):
            build_case(ORIGINAL, Case("full", "", program=("encode_ret()",) * ROM_SIZE))

    def test_fail_closed_if_rom_changes(self):
        with self.assertRaises(ValueError):
            build_case(ORIGINAL.replace("ROM_SIZE: i64 = 17", "ROM_SIZE: i64 = 18"), CASES[1])
        with self.assertRaises(ValueError):
            build_case(ORIGINAL.replace("encode_movi(0u8, 10u16),", "encode_movi(0u8, 8u16),"), CASES[1])

if __name__ == "__main__":
    unittest.main()
