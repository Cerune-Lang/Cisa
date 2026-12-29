"""Check that incorrect observations fail even if the program prints the right number."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_cpu import BUTTONS, CASES, HALT, OUT, Case, check_trace, pack

PROGRAM = Case("two_words", pack(OUT, HALT), "0\n", (0, 1))
TRACE = (
    b'0\n'
    b'{pc: 0, word: 50331648, after: {regs: [0, 0, 0, 0, 0, 0, 0, 0], '
    b'pc: 1, sp: 16, zero: true, carry: false, state: Running{}}}\n'
    b'{pc: 1, word: 4278190080, after: {regs: [0, 0, 0, 0, 0, 0, 0, 0], '
    b'pc: 1, sp: 16, zero: true, carry: false, state: Halt{}}}\n'
)


class CpuRegressionTests(unittest.TestCase):
    def test_images(self):
        self.assertEqual(len({c.name for c in CASES}), len(CASES))
        self.assertEqual(len({c.image for c in CASES}), len(CASES))
        self.assertEqual(BUTTONS[:4], b"\x03\x00\x00\x01")
        self.assertEqual(BUTTONS[-4:], b"\x00\x00\x00\xff")
        self.assertEqual(max(len(c.image) for c in CASES), 65536 * 4)

    def test_fetch_order(self):
        check_trace(PROGRAM, TRACE)
        guest, first, second = TRACE.splitlines(keepends=True)
        for result in (first + second, guest + second, guest + first + first + second,
                       guest + second + first, first + second + guest, TRACE + b"0\n"):
            with self.subTest(result=result), self.assertRaises(ValueError):
                check_trace(PROGRAM, result)

    def test_final_pc_without_a_following_fetch(self):
        cases = {case.name: case for case in CASES}
        for name, pc in (("bad_jmp", 1), ("zero_at_reset", 2),
                         ("fall_through", 1), ("loop", 0)):
            with self.subTest(name=name):
                case = cases[name]
                word = int.from_bytes(case.image[:4], "little")
                step = (b'{pc: 0, word: %d, after: {regs: [0, 0, 0, 0, 0, 0, 0, 0], '
                        b'pc: %d, sp: 16, zero: true, carry: false, state: Running{}}}\n'
                        % (word, pc))
                # OUT prints before its step. The fetch error or limit comes last.
                before, after = b"", case.output.encode()
                if word == OUT:
                    before, after = b"0\n", b"pc out of range\n1\n"
                prefix = before + step * (len(case.pcs) - 1)
                check_trace(case, prefix + step + after)
                wrong = step.replace(b'pc: %d, sp:' % pc, b'pc: 999, sp:')
                with self.assertRaisesRegex(ValueError, "final PC"):
                    check_trace(case, prefix + wrong + after)

    def test_branches_and_store_preserve_registers_stack_and_flags(self):
        # With r7 set to one, JZ falls through. At reset it jumps.
        mov = 0x01070001
        for name, words, target in (
            ("jmp", (0x05000003,), 3),
            ("taken", (0x06000003,), 3),
            ("fallthrough", (mov, 0x06000003), 2),
            ("store", (mov, 0x0807000F), 2),
        ):
            output = f"pc out of range\n{target}\n"
            case = Case(name, pack(*words), output, tuple(range(len(words))), "Running", target)
            pc = len(words) - 1
            regs = [0] * 7 + [pc]
            zero = "false" if pc else "true"

            def record(index, after, values, sp=16, z=zero, carry="false"):
                return (f"{{pc: {index}, word: {words[index]}, after: {{regs: {values}, pc: {after}, "
                        f"sp: {sp}, zero: {z}, carry: {carry}, state: Running{{}}}}}}\n").encode()

            prefix = record(0, 1, regs) if pc else b""
            check_trace(case, prefix + record(pc, target, regs) + output.encode())
            altered = [
                record(pc, target, regs, sp=15),
                record(pc, target, regs, z="true" if pc else "false"),
                record(pc, target, regs, carry="true"),
            ]
            for i in range(8):
                wrong = regs.copy()
                wrong[i] = 9
                altered.append(record(pc, target, wrong))
            for i, trace in enumerate(altered):
                with self.subTest(case=name, change=i), self.assertRaisesRegex(ValueError, "changed registers"):
                    check_trace(case, prefix + trace + output.encode())

    def test_halt_retains_carry(self):
        guest, first, last = TRACE.splitlines(keepends=True)
        with self.assertRaisesRegex(ValueError, "stop changed"):
            check_trace(PROGRAM, guest + first + last.replace(b"carry: false", b"carry: true"))

    def test_check_actual_state_even_if_output_matches(self):
        for old, new in [(b'word: 50331648', b'word: 0'),
                         (b'pc: 1, sp:', b'pc: 0, sp:'),
                         (b'sp: 16', b'sp: 17'),
                         (b'sp: 16', b'sp: 5'),
                         (b'regs: [0, ', b'regs: [9, '),
                         (b'pc: 0', b'pc: 70000'),
                         (b'state: Running{}', b'state: Halt{}'),
                         (b'state: Halt{}', b'state: Running{}'),
                         (b'regs: [0, ', b'regs: [')]:
            with self.subTest(field=old), self.assertRaises(ValueError):
                check_trace(PROGRAM, TRACE.replace(old, new, 1))


if __name__ == "__main__":
    unittest.main()
