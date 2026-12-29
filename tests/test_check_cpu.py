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

    def test_stack_steps_even_when_the_next_instruction_hides_the_error(self):
        # CALL writes 1 to RAM[15]. LOAD reads it, then RET uses that same 1.
        words = (0x0B000002, HALT, 0x0700000F, 0x0C000000)
        case = Case("stack_read", pack(*words), "", (0, 2, 3, 1))

        def step(pc, target, sp, r0, state="Running"):
            regs = [r0] + [0] * 7
            return (f"{{pc: {pc}, word: {words[pc]}, after: {{regs: {regs}, pc: {target}, "
                    f"sp: {sp}, zero: {str(not r0).lower()}, carry: false, state: {state}{{}}}}}}\n").encode()

        rows = [step(0, 2, 15, 0), step(2, 3, 15, 1), step(3, 1, 16, 1), step(1, 1, 16, 1, "Halt")]
        check_trace(case, b"".join(rows))
        for index, row in enumerate(rows[:3]):
            for old, new in [(b"carry: false", b"carry: true"), (b"sp: 1", b"sp: 0"),
                             (b"regs: [", b"regs: [9"), (b"zero: true", b"zero: false"),
                             (b"zero: false", b"zero: true")]:
                if old in row:
                    changed = rows.copy()
                    changed[index] = row.replace(old, new)
                    with self.subTest(index=index, field=old), self.assertRaisesRegex(ValueError, "memory step"):
                        check_trace(case, b"".join(changed))

    def test_alu_steps_even_when_the_next_instruction_overwrites_the_error(self):
        case = next(c for c in CASES if c.name == "aliased_alu")
        # Hand-computed results, including unsigned wrap and a write back to r7.
        writes = [
            (1, 5, False), (2, 0xfffffffb, True), (7, 0x8009, True),
            (5, 0xffff7ff2, False), (7, 0x8004, True), (3, 0x8000, False),
            (4, 0xffffffff, False), (5, 0, False), (7, 0x7ffb, False), (7, 0, False),
        ]
        regs = [0] * 8
        lines = []

        def record(pc, zero, carry, state="Running"):
            word = int.from_bytes(case.image[4 * pc:4 * pc + 4], "little")
            after = pc + (state == "Running")
            return (f"{{pc: {pc}, word: {word}, after: {{regs: {regs}, pc: {after}, sp: 15, "
                    f"zero: {str(zero).lower()}, carry: {str(carry).lower()}, state: {state}{{}}}}}}\n").encode()

        lines.append(record(0, True, False))
        for pc, (rd, value, carry) in enumerate(writes, 1):
            regs[rd] = value
            lines.append(record(pc, value == 0, carry))
        lines.append(record(11, True, False, "Halt"))
        check_trace(case, b"".join(lines))

        for pc in range(1, 11):
            for field in (b"zero", b"carry"):
                wrong = lines.copy()
                flag = b"true" if field + b": true" in lines[pc] else b"false"
                flipped = b"false" if flag == b"true" else b"true"
                wrong[pc] = lines[pc].replace(field + b": " + flag, field + b": " + flipped)
                with self.subTest(pc=pc, field=field), self.assertRaisesRegex(ValueError, f"ALU result at PC {pc}"):
                    check_trace(case, b"".join(wrong))

        for old, new in [(b"sp: 15", b"sp: 16"), (b"32772", b"32773"), (b"[0,", b"[1,")]:
            wrong = lines.copy()
            wrong[5] = lines[5].replace(old, new)
            with self.subTest(change=old), self.assertRaisesRegex(ValueError, "ALU result at PC 5"):
                check_trace(case, b"".join(wrong))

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
