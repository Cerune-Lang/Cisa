#!/usr/bin/env python3
"""Run actual Cisa ROM images through the registered apps on all four Cerune routes."""
import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
ROUTES = ("hir", "mir", "ssa", "vm")
HALT = 0xFF000000
OUT = 0x03000000  # r0 starts at zero
# These opcodes can change PC, RAM or guest output while keeping all CPU data.
PRESERVE = {0x03: "OUT", 0x05: "JMP", 0x06: "JZ", 0x08: "STORE"}


def pack(*words):
    return struct.pack(f"<{len(words)}I", *words)


def ram_sweep():
    # Read every word before STORE, after STORE, then after PUSH.
    words = []
    for i in reversed(range(16)):
        words.extend((0x01000001 + i, 0x07020000 + i, 0x08000000 + i))
    # Alternate r0 and r1. One keeps i + 2 from the previous iteration
    # while the other loads i + 1 for the next PUSH.
    words.append(0x01010011)
    for i in reversed(range(16)):
        source = i % 2
        words.extend((0x07000000 + ((1 - source) << 16) + i,
                      0x09000000 + (source << 16), 0x07020000 + i))
    return pack(*words, 0x03020000, HALT)


BUTTONS = pack(0x01000003, 0x01010006, 0x0F020001, 0x0D020201,
               0x03020000, 0x0E030001, 0x03030000, HALT)
DEMO = (0x0100000A, 0x09000000, 0x01000014, 0x09000000,
        0x0A010000, 0x03010000, 0x0A020000, 0x03020000,
        0x0B00000B, 0x03030000, HALT, 0x01030004, 0x0B00000E,
        0x0C000000, 0x01040008, 0x02030304, 0x0C000000)


@dataclass(frozen=True)
class Case:
    name: str
    image: bytes
    output: str
    pcs: tuple
    state: str = "Halt"
    final_pc: Optional[int] = None  # Required if the final step is still Running.


BAD_LENGTH = "expected 1..65536 complete 32-bit words\n"
CASES = (
    Case("nested_calls", pack(*DEMO), "20\n10\n12\n",
         (*range(9), 11, 12, 14, 15, 16, 13, 9, 10)),
    Case("buttons", BUTTONS, "4\n7\n", tuple(range(8))),
    Case("short_call", pack(0x0B000003, 0x03030000, HALT, 0x01031234, 0x0C000000),
         "4660\n", (0, 3, 4, 1, 2)),
    Case("bad_call", pack(0x0B000011, *DEMO[1:]), "call target out of range\n",
         (0,), "BadCall"),
    Case("short_bad_call", pack(OUT, 0x0B000002), "0\ncall target out of range\n",
         (0, 1), "BadCall"),
    Case("call_overflow", pack(0x0B000000), "stack overflow\n",
         (0,) * 17, "StackOverflow"),
    Case("empty_ret", pack(0x0C000000), "stack underflow\n", (0,), "StackUnderflow"),
    Case("bad_ret", pack(0x01000003, 0x09000000, 0x0C000000),
         "return address out of range\n", (0, 1, 2), "BadReturn"),
    Case("ram", pack(0x0100ABCD, 0x0800000F, 0x0701000F, 0x03010000, HALT),
         "43981\n", (0, 1, 2, 3, 4)),
    # PUSH and CALL write RAM[15]. STORE can replace a value or a return address.
    Case("shared_stack", pack(
        0x01010001, 0x04020001, 0x09020000, 0x0703000F, 0x0800000F,
        0x0A040000, 0x0B000009, HALT, HALT, 0x0705000F, 0x01060008,
        0x0806000F, 0x0C000000), "", (0, 1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 8)),
    Case("ram_sweep", ram_sweep(), "2\n", tuple(range(99))),
    Case("bad_load", pack(0x07000010), "ram address out of range\n", (0,), "RamOutOfRange"),
    Case("empty_pop", pack(0x0A000000), "stack underflow\n", (0,), "StackUnderflow"),
    Case("push_overflow", pack(*([0x09000000] * 17)), "stack overflow\n",
         tuple(range(17)), "StackOverflow"),
    Case("bad_call_full", pack(*([0x09000000] * 16), 0x0B000011),
         "call target out of range\n", tuple(range(17)), "BadCall"),
    Case("bad_ram", pack(OUT, 0x08000010), "0\nram address out of range\n",
         (0, 1), "RamOutOfRange"),
    Case("bad_opcode", pack(OUT, 0xFE000000), "0\nunknown opcode\n254\n",
         (0, 1), "UnknownOpcode"),
    # A JMP or taken JZ updates the PC. The next fetch detects a missing word.
    Case("bad_jmp", pack(0x05000001), "pc out of range\n1\n", (0,), "Running", final_pc=1),
    Case("zero_at_reset", pack(0x06000002, OUT), "pc out of range\n2\n", (0,), "Running", final_pc=2),
    Case("fall_through", pack(OUT), "0\npc out of range\n1\n", (0,), "Running", final_pc=1),
    Case("last_word", pack(0x0500FFFF) + bytes(65534 * 4) + pack(HALT),
         "", (0, 65535)),
    Case("last_step", pack(*([0x01000000] * 99), HALT), "", tuple(range(100))),
    Case("loop", pack(0x05000000), "cycle limit reached\n", (0,) * 100, "Running", final_pc=0),
    Case("empty", b"", BAD_LENGTH, ()),
    Case("partial", pack(OUT) + b"\xff", BAD_LENGTH, ()),
    # Preserve the original ALU cases, including the branch skipped when r3 == 0.
    Case("button_masks", pack(
        0x0101000A, 0x01020006, 0x0D030102, 0x03030000, 0x0E040102,
        0x03040000, 0x0F020102, 0x03020000, 0x0D030302, 0x0600000B,
        0x03040000, 0x03030000, 0x0E030301, 0x0600000F, 0x03030000, HALT),
         "2\n14\n12\n0\n10\n", (*range(10), *range(11, 16))),
    Case("register_fields", pack(
        0x0100000A, 0x01070006, 0x01010009, 0x0D0808FF, OUT,
        0x0EFF0108, 0x03070000, 0x0F01FF01, 0x03010000, HALT),
         "2\n11\n2\n", tuple(range(10))),
    Case("high_bits_and_carry", pack(
        0x01010003, 0x01020005, 0x04030002, 0x04040001, 0x0D040304, 0x03040000,
        0x04040001, 0x0E040304, 0x03040000, 0x04040001, 0x0F040401, 0x03040000, HALT),
         "4294967289\n4294967295\n4294967294\n", tuple(range(13))),
    # SUB borrows, PUSH leaves SP at 15. JZ falls through, then ADD wraps
    # r2 to zero and the next JZ jumps over the first HALT.
    Case("preserve_after_push", pack(
        0x01010001, 0x04020001, 0x09010000, 0x0802000E, 0x06000006,
        0x05000006, 0x02020201, 0x06000009, HALT, HALT),
         "", (0, 1, 2, 3, 4, 5, 6, 7, 9)),
    # MOVI preserves borrow, XOR clears it, ADD sets carry with rd == rs2.
    # SUB writes a nonzero r7 before OR overwrites it with zero.
    Case("aliased_alu", pack(
        0x09000000, 0x01010005, 0x04020001, 0x01FF8009, 0x0F050207, 0x02FF0AFF,
        0x0D030207, 0x0E040207, 0x0F050505, 0x04070301, 0x0E070505, HALT), "", tuple(range(12))),
    Case("wrapping_flags", pack(
        0x01010001, 0x04020001, 0x02020201, 0x02020101, 0x04020101, HALT),
         "", tuple(range(6))),
)

@dataclass(frozen=True)
class Snapshot:
    pc: int
    after: int
    sp: int
    zero: bool
    carry: bool
    state: str
    regs: tuple


STEP = re.compile(
    r'\{pc: (\d+), word: (\d+), after: \{regs: \[([0-9, ]+)\], pc: (\d+), '
    r'sp: (\d+), zero: (true|false), carry: (true|false), state: ([A-Za-z]+)\{\}\}\}\n'
)


def check_alu(word, before, after):
    """Read both operands before replacing the destination, even when they alias."""
    op = word >> 24
    left = before.regs[(word >> 8) & 7]
    right = before.regs[word & 7]
    carry = False
    if op == 0x01:
        value = word & 0xffff
        carry = before.carry
    elif op == 0x02:
        value = left + right
        carry = value > 0xffffffff
    elif op == 0x04:
        value = left - right
        carry = value < 0
    elif op == 0x0d:
        value = left & right
    elif op == 0x0e:
        value = left | right
    elif op == 0x0f:
        value = left ^ right
    else:
        return

    value &= 0xffffffff
    regs = list(before.regs)
    regs[(word >> 16) & 7] = value
    expected = (tuple(regs), before.sp, value == 0, carry)
    if (after.regs, after.sp, after.zero, after.carry) != expected:
        raise ValueError(f"wrong ALU result at PC {after.pc}: expected {expected}, got {after}")


def check_memory(word, before, after, ram, words):
    """Replay stack and data accesses against the same 16 words of RAM."""
    op = word >> 24
    if not 0x07 <= op <= 0x0c:
        return
    rd, addr = (word >> 16) & 7, word & 0xffff
    sp, zero = before.sp, before.zero
    regs = list(before.regs)
    pc = after.pc + 1
    fault = None
    if op in (0x07, 0x08) and addr >= len(ram):
        fault = "RamOutOfRange"
    elif op == 0x0b and addr >= words:
        fault = "BadCall"
    elif op in (0x09, 0x0b) and sp == 0:
        fault = "StackOverflow"
    elif op in (0x0a, 0x0c) and sp == len(ram):
        fault = "StackUnderflow"
    elif op == 0x0c and ram[sp] >= words:
        fault = "BadReturn"
    if fault:
        if after.state != fault:
            raise ValueError(f"expected {fault} at PC {after.pc}")
        return  # check_trace also checks that a fault preserves the CPU.

    if op == 0x08:  # STORE
        ram[addr] = regs[rd]
    elif op in (0x09, 0x0b):  # PUSH or CALL
        sp -= 1
        ram[sp] = regs[rd] if op == 0x09 else pc
        if op == 0x0b:
            pc = addr
    elif op == 0x0c:  # RET
        pc = ram[sp]
        sp += 1
    else:  # LOAD or POP
        regs[rd] = ram[addr if op == 0x07 else sp]
        zero = regs[rd] == 0
        if op == 0x0a:
            sp += 1

    expected = Snapshot(after.pc, pc, sp, zero, before.carry, "Running", tuple(regs))
    if after != expected:
        raise ValueError(f"wrong memory step at PC {after.pc}: expected {expected}, got {after}")


def check_trace(case, output):
    """Check fetch order and register snapshots. Every other byte belongs to the guest."""
    lines = output.decode("ascii").splitlines(keepends=True)
    steps, guest = [], []
    ram = [0] * 16
    previous = Snapshot(0, 0, 16, True, False, "Running", (0,) * 8)
    since_step = []
    for line in lines:
        match = STEP.fullmatch(line)
        if not match:
            guest.append(line)
            since_step.append(line)
            continue
        pc, word, regs, after, sp, zero, carry, state = match.groups()
        regs = tuple(map(int, regs.split(", ")))
        pc, word = int(pc), int(word)
        if pc != previous.after or pc >= len(case.image) // 4:
            raise ValueError(f"unexpected fetch at PC {pc}")
        if len(regs) != 8 or struct.unpack_from("<I", case.image, pc * 4)[0] != word:
            raise ValueError("wrong register count or fetched word")
        current = Snapshot(pc, int(after), int(sp), zero == "true", carry == "true", state, regs)
        opcode = word >> 24
        is_out = opcode == 0x03
        expected = [f"{previous.regs[(word >> 16) & 7]}\n"] if is_out else []
        if since_step != expected:
            raise ValueError(f"output not attached to its OUT at PC {pc}")
        if opcode in PRESERVE or state != "Running":
            if (current.regs, current.sp, current.zero, current.carry) != (
                    previous.regs, previous.sp, previous.zero, previous.carry):
                action = PRESERVE.get(opcode, "stop")
                raise ValueError(f"{action} changed registers, SP or flags at PC {pc}")
        check_alu(word, previous, current)
        check_memory(word, previous, current, ram, len(case.image) // 4)
        steps.append(current)
        previous = current
        since_step.clear()
    if "".join(guest) != case.output or tuple(s.pc for s in steps) != case.pcs:
        raise ValueError("guest output or fetch order changed with tracing")
    for i, s in enumerate(steps):
        if not 0 <= s.sp <= 16 or s.state != (case.state if i == len(steps) - 1 else "Running"):
            raise ValueError(f"unexpected stack pointer or termination at PC {s.pc}")
        if s.state != "Running" and s.after != s.pc:
            raise ValueError("a stopped CPU advanced its PC")
    # A failed fetch or the step limit leaves no next instruction to check against.
    if steps and case.state == "Running" and steps[-1].after != case.final_pc:
        raise ValueError(f"expected final PC {case.final_pc}, got {steps[-1].after}")
    if case.name == "short_call" and [s.sp for s in steps] != [15, 15, 16, 16, 16]:
        raise ValueError("CALL/RET stack mismatch")
    expected_sp = {"bad_call": 16, "short_bad_call": 16, "bad_ret": 15, "call_overflow": 0}
    if case.name in expected_sp and steps[-1].sp != expected_sp[case.name]:
        raise ValueError("fault changed SP")
    if case.name == "high_bits_and_carry" and [s.after for s in steps if s.carry] != [3, 4, 7, 10]:
        raise ValueError("logic failed to clear carry")
    if case.name == "preserve_after_push":
        if any(s.sp != 15 or not s.carry or s.zero != (s.pc >= 6) for s in steps[2:]):
            raise ValueError("expected SP=15 and carry set from PUSH through HALT, zero set by ADD")
    if case.name == "wrapping_flags":
        flags = [(s.regs[2], s.zero, s.carry) for s in steps[1:-1]]
        if flags != [(4294967295, False, True), (0, True, True),
                     (2, False, False), (0, True, False)]:
            raise ValueError(f"wrong wrapping results: {flags}")


def invoke(cmd, timeout, *, code=None):
    result = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=timeout, cwd=ROOT, check=False)
    if code is not None:
        if (result.returncode == 0 or result.stdout or b"file-v1 " not in result.stderr
                or f"code={code} ".encode() not in result.stderr):
            raise ValueError(f"expected file-v1 {code} and empty stdout")
    elif result.returncode or result.stderr:
        raise ValueError(f"exit {result.returncode}, stderr {result.stderr[:300]!r}")
    return result.stdout


def project(binary, app, route):
    return [binary, "project", "run", app, "--manifest", "Cerune.toml",
            "--allow-read", ".", "--route", route]


def verify(binary, timeout, native):
    with tempfile.TemporaryDirectory(prefix="cisa-rom-") as folder:
        root = Path(folder)
        runners = {}
        demo_traces = {}
        for route in ROUTES:
            data = root / route
            data.mkdir()
            write = [*project(binary, "buttons", route), "--file-root", data]
            if invoke(write, timeout) or (data / "buttons.rom").read_bytes() != BUTTONS:
                raise ValueError(f"{route} encoded different button instructions")
            demo_traces[route] = invoke([*project(binary, "cpu", route), "--", "--trace"], timeout)
            run = project(binary, "rom", route)
            invoke([*run, "--", "buttons.rom"], timeout, code="unconfigured")
            runners[route] = [*run, "--file-root", data, "--"]
        if native:
            data = root / "native"
            data.mkdir()
            runners["native"] = [native, "--cerune-runtime-v1", "--file-root", data, "--"]

        for case in CASES:
            reference = None
            for route, cmd in runners.items():
                path = root / route / "case.rom"
                path.write_bytes(case.image)
                try:
                    plain = invoke([*cmd, path.name], timeout)
                    traced = invoke([*cmd, path.name, "--trace"], timeout)
                    if plain != case.output.encode("ascii") or path.read_bytes() != case.image:
                        raise ValueError(f"unexpected output {plain[:100]!r} or modified ROM")
                    check_trace(case, traced)
                    if case.name == "nested_calls" and route in demo_traces and traced != demo_traces[route]:
                        raise ValueError("built-in and external ROM traces differ")
                    if reference is not None and traced != reference:
                        raise ValueError("trace differs from HIR")
                    reference = traced
                except ValueError as e:
                    raise ValueError(f"{case.name} [{route}]: {e}") from e
            print(f"PASS {case.name}")

        for route, cmd in runners.items():
            (root / route / "too-long.rom").write_bytes(pack(OUT) + bytes(262141))
            invoke([*cmd, "too-long.rom"], timeout, code="limit-exceeded")
            invoke([*cmd, "missing.rom"], timeout, code="not-found")
            invoke([*cmd, "../other.rom"], timeout, code="invalid-name")
            for args in ([], ["--trace"], ["missing.rom", "--other"], ["missing.rom", "--trace", "extra"]):
                if invoke([*cmd, *args], timeout) != b"usage: rom FILE [--trace]\n":
                    raise ValueError(f"{route}: usage")
        print(f"Cisa: {len(CASES)} ROMs x {len(runners)} routes, with and without tracing")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default="cerune")
    parser.add_argument("--native", type=Path, help="also check the linked rom executable")
    parser.add_argument("--timeout", type=int, default=30)
    args = parser.parse_args()
    binary = shutil.which(args.binary)
    if not binary:
        parser.error("Cerune executable not found")
    if not 1 <= args.timeout <= 120:
        parser.error("timeout must be 1..120 seconds")
    try:
        verify(Path(binary).resolve(), args.timeout, args.native.resolve() if args.native else None)
    except (OSError, ValueError, struct.error, subprocess.TimeoutExpired) as error:
        sys.exit(f"FAIL Cisa: {error}")


if __name__ == "__main__":
    main()
