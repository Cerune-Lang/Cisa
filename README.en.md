# Cisa

[日本語](README.md)

Cisa is a small 32-bit virtual CPU written in Cerune. Assemble a ROM, run it and follow the registers, flags and stack after each instruction. The project explores what a CPU, memory and I/O need from the language as a first step toward hardware experiments.

## Run the CPU

Install [Cerune v0.12.0](https://github.com/Cerune-Lang/Cerune/releases/tag/v0.12.0) and run these commands from the project directory.

```sh
cerune project run cpu --manifest Cerune.toml --allow-read .
```

The [built-in ROM](src/cpu.ceru) pops two values from the stack, then calls a subroutine that calls another one. It prints `20`, `10` and `12` on successive lines. Append `-- --trace` to follow calls and returns and register changes.

## Make and inspect a ROM

```sh
mkdir roms
cerune project run buttons --manifest Cerune.toml --allow-read . --file-root roms
cerune project run rom --manifest Cerune.toml --allow-read . --file-root roms -- buttons.rom
cerune project run rom --manifest Cerune.toml --allow-read . --route vm --file-root roms -- buttons.rom --trace
```

`--allow-read .` lets Cerune read the project sources. `--file-root roms` connects the running program to the directory that holds the ROM. Use a fresh directory to create another copy.

| Application | What to expect |
| --- | --- |
| [buttons](src/buttons.ceru) | Creates a new 32-byte `buttons.rom` with eight instructions. |
| [rom](src/rom.ceru) | Takes a file name after `--`. The button states change from 011 to 110. The newly pressed bit gives 4 and the union gives 7. |
| rom with `--trace` | Prints one record after each instruction. The first record has `pc: 0`, the instruction integer in `word`, and the updated CPU in `after`. Register 0 now contains 3 and the next PC is 1. Each OUT prints its value just before its record. The `state` field shows `Running{}`, `Halt{}` or the reason an instruction failed, such as `BadCall{}`. Review register contents before sharing a trace. |

A linked executable takes the same inputs as `./rom --cerune-runtime-v1 --file-root roms -- buttons.rom --trace`.

## What the CPU reads

The [encoder](src/isa.ceru) stores each 32-bit instruction as four little-endian bytes. The file starts with instruction 0. For example, `03 00 00 01` encodes `0x01000003`, or `MOVI r0, 3`. The [CPU](src/machine.ceru) reads the file once and fetches four bytes at offset `4 × PC` for each step.

- The register file contains eight 32-bit values. The low three bits of a register field select the register. There are 16 words of RAM. A push decrements SP from its initial value of 16 before storing a word. CALL uses this same stack for return addresses.
- A ROM holds 1 to 65,536 instructions, covering the 16-bit address range. An empty or incomplete image stops before instruction 0. CALL and RET check the target before updating SP. A jump updates PC and the next fetch checks its address.
- HALT can finish on step 100. If the CPU is still running after that step, it prints `cycle limit reached`. CPU faults and image shape errors appear on standard output. File operations such as reading without a connection or exceeding the 262,144-byte limit stop with Cerune's `file-v1` diagnostic.

## Reproduce the checks

```sh
cerune project check --manifest Cerune.toml --allow-read . --sources
cerune project test --manifest Cerune.toml --tests Cerune.test.toml --allow-read .
python -B -m unittest discover -s tests -v
python -B scripts/check_cpu.py --binary cerune
```

[Registered tests](Cerune.test.toml) cover the built-in ROM, the 64 bytes for all 16 instruction encodings and the missing file name. The [comparison script](scripts/check_cpu.py) checks 31 images with and without traces on HIR, MIR, SSA and VM.

In one example the CPU visits instructions 0 → 3 → 4 → 1 → 2, prints 4660 and restores SP to 16. In `shared_stack`, CALL saves return address 7 in RAM slot 15. LOAD reads 7, STORE replaces it with 8 and RET returns to instruction 8. The checker tracks all 16 words and checks registers, flags, SP and the next PC after each memory instruction, even when the program prints nothing.

In `ram_sweep`, each RAM word at address `i` reads as 0 initially, `i + 1` after STORE and `i + 2` after PUSH. The output only shows the last value at address 0, so the checker inspects each LOAD. Other cases check the last address, stack faults, arithmetic flags, output before a fault and the 100-step limit.

For `MOVI`, arithmetic and bitwise instructions, the checker computes the expected registers and flags from the values before the instruction. In `buttons`, the third instruction writes `3 XOR 6 = 5` and clears both Zero and Carry. The checker catches a wrong flag even if the next instruction overwrites it.

`JZ` reads Zero to choose the next instruction. Whether the jump is taken or falls through, all eight registers, SP, Zero and Carry must retain their previous values. The checker tests this rule for `JMP`, `STORE`, `OUT` and stopped instructions too, so it can catch an error even when every route agrees.

The checker also verifies the final `after.pc` when the next instruction has no trace record. A jump to instruction 1 in a one-word ROM leaves PC at 1. The next fetch prints `pc out of range` followed by `1`. A jump back to 0 leaves PC at 0 even on step 100.

[CI](.github/workflows/project.yml) also supplies the linked Linux executable via `--native` and verifies that the packaged built-in demo still prints the same three lines.
