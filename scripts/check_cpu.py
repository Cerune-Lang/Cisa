#!/usr/bin/env python3
"""Validate Cisa's CALL/RET, arithmetic and 32-bit logic on Cerune's four execution routes."""
import argparse
from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ROM_HEADER = "program: [u32; ROM_SIZE] = ["
ROM_SIZE = 17
FIRST = "encode_movi(0u8, 10u16),"
SECOND = "encode_movi(0u8, 20u16),"
ROUTES = (
    ("IR", ("run",)),
    ("MIR", ("run-mir",)),
    ("SSA", ("run-mir", "--ssa")),
    ("VM", ("run-vm",)),
)

@dataclass(frozen=True)
class Case:
    name: str
    expected: str
    replacements: tuple = ()
    program: tuple = ()


def rrr_word(opcode, rd, rs1, rs2):
    # Exercise the decoder independently of the CPU's own instruction encoders.
    word = int.from_bytes(bytes((opcode, rd, rs1, rs2)), "big")
    return f"{word}u32"


CASES = (
    Case("normal", "20\n10\n12\n"),
    Case("bad_call", "call target out of range\n",
         ((FIRST, "encode_call(17u16),"),)),
    Case("call_overflow", "stack overflow\n",
         ((FIRST, "encode_call(0u16),"),)),
    Case("empty_ret", "stack underflow\n",
         ((FIRST, "encode_ret(),"),)),
    Case("bad_ret", "return address out of range\n",
         ((FIRST, "encode_movi(0u8, 17u16),"),
          (SECOND, "encode_jmp(13u16),"))),
    # Buttons 1010 and 0110: held in both samples, either sample, or changed.
    Case("button_masks", "2\n14\n12\n0\n10\n", program=(
        "encode_movi(1u8, 10u16)",
        "encode_movi(2u8, 6u16)",
        "encode_and(3u8, 1u8, 2u8)",
        "encode_out(3u8)",
        "encode_or(4u8, 1u8, 2u8)",
        "encode_out(4u8)",
        "encode_xor(2u8, 1u8, 2u8)",  # overwrite the second input
        "encode_out(2u8)",
        "encode_and(3u8, 3u8, 2u8)",  # 2 & 12 = 0, overwrite the first input
        "encode_jz(11u16)",
        "encode_out(4u8)",             # skipped
        "encode_out(3u8)",
        "encode_or(3u8, 3u8, 1u8)",   # clear zero
        "encode_jz(15u16)",
        "encode_out(3u8)",             # reached
    )),
    # Print the next PC while carry is set. Only the borrowing SUB instructions
    # should produce these PCs. OUT prints each full 32-bit logic result.
    Case("high_bits_and_carry", "3\n4\n4294967289\n7\n4294967295\n10\n4294967294\n",
         replacements=(("cycles = cycles + 1;",
                        "if machine.cpu.carry { print(machine.cpu.pc); }\n"
                        "        cycles = cycles + 1;"),),
         program=(
             "encode_movi(1u8, 3u16)",
             "encode_movi(2u8, 5u16)",
             "encode_sub(3u8, 0u8, 2u8)",  # 0xfffffffb
             "encode_sub(4u8, 0u8, 1u8)",  # 0xfffffffd
             "encode_and(4u8, 3u8, 4u8)",  # 0xfffffff9
             "encode_out(4u8)",
             "encode_sub(4u8, 0u8, 1u8)",
             "encode_or(4u8, 3u8, 4u8)",   # 0xffffffff
             "encode_out(4u8)",
             "encode_sub(4u8, 0u8, 1u8)",
             "encode_xor(4u8, 4u8, 1u8)",  # 0xfffffffe
             "encode_out(4u8)",
         )),
    # Each RRR field uses its low three bits: 8 selects r0, 255 selects r7.
    Case("register_fields", "2\n11\n2\n", program=(
        "encode_movi(0u8, 10u16)",
        "encode_movi(7u8, 6u16)",
        "encode_movi(1u8, 9u16)",
        rrr_word(13, 8, 8, 255),   # AND r0, r0, r7
        "encode_out(0u8)",
        rrr_word(14, 255, 1, 8),   # OR  r7, r1, r0
        "encode_out(7u8)",
        rrr_word(15, 1, 255, 1),   # XOR r1, r7, r1
        "encode_out(1u8)",
    )),
    # After the initial MOVI, report r2, zero and carry after each ADD or SUB.
    Case("wrapping_flags",
         "4294967295\nfalse\ntrue\n0\ntrue\ntrue\n2\nfalse\nfalse\n0\ntrue\nfalse\n",
         replacements=(("cycles = cycles + 1;",
                        "if cycles > 0 && !machine.cpu.halted {\n"
                        "            print(machine.cpu.regs[2]);\n"
                        "            print(machine.cpu.zero);\n"
                        "            print(machine.cpu.carry);\n"
                        "        }\n        cycles = cycles + 1;"),),
         program=(
             "encode_movi(1u8, 1u16)",
             "encode_sub(2u8, 0u8, 1u8)",  # 0 - 1 borrows
             "encode_add(2u8, 2u8, 1u8)",  # 0xffffffff + 1 wraps to zero
             "encode_add(2u8, 1u8, 1u8)",  # 1 + 1 clears both flags
             "encode_sub(2u8, 1u8, 1u8)",  # 1 - 1 sets only zero
         )),
)

def build_case(original, case):
    # The fixtures depend on the 17-word demonstration ROM. Fail rather than
    # silently testing the original program if a future edit changes that ROM.
    if original.count(f"const ROM_SIZE: i64 = {ROM_SIZE};") != 1:
        raise ValueError("expected the 17-instruction demonstration ROM")
    if original.count(ROM_HEADER) != 1:
        raise ValueError("cannot locate the demonstration ROM")
    result = original
    if case.program:
        start = original.index(ROM_HEADER) + len(ROM_HEADER)
        end = original.find("];", start)
        if end == -1 or len(case.program) >= ROM_SIZE:
            raise ValueError(f"{case.name}: expected space for a terminating HALT")
        words = case.program + ("encode_halt()",) * (ROM_SIZE - len(case.program))
        body = "".join(f"\n        {word}," for word in words)
        result = original[:start] + body + "\n    " + original[end:]
    for old, new in case.replacements:
        if result.count(old) != 1:
            raise ValueError(f"{case.name}: expected one occurrence of {old!r}")
        result = result.replace(old, new, 1)
    return result

def run_command(argv, timeout):
    try:
        return subprocess.run(
            argv, stdin=subprocess.DEVNULL, capture_output=True,
            timeout=timeout, check=False,
        ), None
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, f"{type(error).__name__}: {error}"

def check_case(binary, path, case, timeout):
    failures = 0
    result, error = run_command([str(binary), "check", str(path)], timeout)
    if error or result.returncode != 0 or result.stderr:
        print(f"FAIL {case.name} [check]: {error or result.stderr!r}", file=sys.stderr)
        return 1
    print(f"PASS {case.name} [check]")
    for route_name, route in ROUTES:
        # --ssa follows the source path in Cerune's CLI.
        command = [str(binary), route[0], str(path), *route[1:]]
        result, error = run_command(command, timeout)
        if error:
            print(f"FAIL {case.name} [{route_name}]: {error}", file=sys.stderr)
            failures += 1
            continue
        if (result.returncode == 0 and result.stdout == case.expected.encode("utf-8")
                and not result.stderr):
            print(f"PASS {case.name} [{route_name}]")
        else:
            failures += 1
            print(
                f"FAIL {case.name} [{route_name}]: "
                f"exit={result.returncode} stdout={result.stdout!r} "
                f"stderr={result.stderr[:500]!r} expected={case.expected!r}",
                file=sys.stderr,
            )
    return failures

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default="cerune", help="Cerune binary or executable path")
    parser.add_argument("--source", type=Path, default=ROOT / "src" / "cpu.ceru")
    parser.add_argument("--timeout", type=int, default=30)
    args = parser.parse_args(argv)
    if not 1 <= args.timeout <= 120:
        parser.error("timeout must be 1..120 seconds")
    binary = shutil.which(args.binary)
    if binary is None and Path(args.binary).is_file():
        binary = str(Path(args.binary).resolve())
    if binary is None:
        parser.error(f"Cerune executable not found: {args.binary}")
    try:
        original = args.source.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="cisa-cpu-") as tmp:
            failures = 0
            for case in CASES:
                path = Path(tmp) / f"{case.name}.ceru"
                path.write_text(build_case(original, case), encoding="utf-8")
                failures += check_case(binary, path, case, args.timeout)
    except (OSError, ValueError) as error:
        print(f"FAIL Cisa regression setup: {error}", file=sys.stderr)
        return 1
    print(f"Cisa CPU: {len(CASES)} cases x {len(ROUTES)} routes; failures: {failures}")
    return int(failures != 0)

if __name__ == "__main__":
    sys.exit(main())
