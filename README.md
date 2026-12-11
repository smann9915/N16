# N16 (Nano-16): assembler and simulator (Final Project, Module 2)

N16 (short for **Nano-16**) is a 16-bit teaching assembly language designed in Module 1. The "N" stands for Nano: a tiny language you can hold in your head. This project is a custom
**assembler** (`n16asm.py`) and **simulator** (`n16sim.py`) for it, written in Python with
no third-party packages. Tested on Python 3.12; it uses only the standard library.

## Quick start

Run everything from this folder.

```
python n16asm.py examples/sum.n16 -o sum.hex     # assemble  -> sum.hex
python n16sim.py sum.hex                          # run       -> prints 55

python n16asm.py examples/max.n16 -o max.hex
echo 7 12 | python n16sim.py max.hex              # prints 12   (or: --input "7 12")

python -m unittest discover -v                    # run all 99 tests (about 5 seconds)
python demo.py                                    # the proof-of-concept demo
```

### Display and Pong

```
python n16asm.py examples/pong.n16 -o pong.hex
python n16display.py pong.hex                     # opens the 768x768 game window (W/S or Up/Down, Space = new game)
python n16display.py pong.hex --snapshot 60       # no window: prints the screen as text
```

See `docs/DISPLAY.md` for the memory-mapped display and keyboard (no new instructions were needed).

On some systems the command is `python3` instead of `python`.

## Command-line options

| Command | Option | Meaning |
|---|---|---|
| `n16asm.py SRC` | `-o OUT.hex` | output file (default: `SRC` with a `.hex` extension) |
| | `-l FILE` | also write a listing (address, word, line number, source) |
| `n16sim.py PROG.hex` | `--input "1 2 3"` | integers for `IN` (default: read stdin) |
| | `--max-steps N` | step limit, default 1,000,000 |
| | `--trace` | print each executed instruction and registers to stderr |
| | `--dump` | print final registers and flags to stderr |

Exit codes: `0` success, `1` assembly or runtime error, `2` unreadable file or bad `.hex`.

## Language summary

16-bit words, registers `R0`-`R7` (`SP` = `R7`, starts at `0xFFFF`), flags Z N C V, 65,536 words of
word-addressed memory shared by code and data, every instruction one word. Full specification: Module 1.

| Opcode | Instructions | Opcode | Instructions |
|---|---|---|---|
| 0x0 | `ADD SUB AND OR XOR SHL SHR NOT` (func in bits 2-0) | 0x8 | `RET` |
| 0x1 | `ADDI rd, rs, imm6` (-32..31) | 0x9 / 0xA | `PUSH rd` / `POP rd` |
| 0x2 | `LDI rd, imm9` (-256..255) | 0xB | `IN rd` |
| 0x3 / 0x4 | `LD rd, [rs+imm6]` / `ST rd, [rs+imm6]` | 0xC / 0xD | `OUT rd` / `OUTC rd` |
| 0x5 | `BR BEQ BNE BLT BGE BHS BLO label` | 0xE | `HLT` |
| 0x6 | `CMP rs, rt` | 0xF | `NOP` |
| 0x7 | `CALL label` (address 0..4095) | | `MOV rd, rs` is a pseudo-instruction for `ADDI rd, rs, 0` |

Source syntax: `[label:] [mnemonic operands] [; comment]`. Numbers: `12`, `0x1F`, `0b101`, `'A'`.
Directives: `.word v1, v2, ...` and `.equ NAME, value`.

## Files

```
n16asm.py, n16sim.py     command-line tools
n16/isa.py               encoding tables, decoder, disassembler (shared by both tools)
n16/assembler.py         two-pass assembler
n16/simulator.py         simulator and .hex loader
examples/                sum.n16, max.n16, mul.n16 (Module 1 programs), pong.n16
tests/test_n16.py        64 automated tests (language)
tests/test_display.py    35 automated tests (display, keyboard, Pong)
demo.py                  proof-of-concept demo
n16display.py            display window with keyboard input (or --snapshot text mode)
n16/display.py           framebuffer and text-rendering helpers
docs/DISPLAY.md          memory map, how to use the display, how Pong works
results/                 recorded outputs: test_results.txt, example_outputs.txt, demo_output.txt
PROGRESS_REPORT.md       completed / blocked / remaining work, deviations and design decisions
```

## Sources and collaboration

Replace this paragraph with your own statement before submitting. This implementation was drafted
with AI assistance (Claude, Anthropic) from the Module 1 specification; list any other sources or
collaborators here, as your course's academic integrity policy requires.
