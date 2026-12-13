# N16 (Nano-16): a 16-bit assembly language with a display

N16 is a small 16-bit teaching assembly language designed to be easy to decode by hand. Every instruction is
exactly one 16-bit word (MIPS uses 32), there are only five instruction formats, and the immediates are small.
This project contains everything needed to write, assemble, and run N16 programs:

- an **assembler** (`n16asm.py`) that turns `.n16` source into machine code,
- a **simulator** (`n16sim.py`) that runs the machine code in the terminal,
- a **display window** (`n16display.py`) with a 48x48 colour screen and keyboard input, and
- **Pong**, a complete game written in N16 assembly (`examples/pong.n16`).

Everything is written in Python and uses only the standard library. The display window also needs `tkinter`,
which comes with the standard Windows and macOS Python installers.

## Requirements

- Python 3.8 or newer (developed and tested with Python 3.12)
- `tkinter` for the display window only. Everything else, including the tests, works without it.

## Quick start

Run all commands from the project folder. On some systems the command is `python3` instead of `python`.

**Run a text program**
```
python n16asm.py examples/sum.n16 -o sum.hex      # assemble  -> sum.hex
python n16sim.py sum.hex                          # run       -> prints 55
```

**Run a program that reads input**
```
python n16asm.py examples/max.n16 -o max.hex
echo 7 12 | python n16sim.py max.hex              # prints 12   (or: --input "7 12")
```

**Solve a quadratic (interactive)**
```
python n16asm.py examples/quad.n16 -o quad.hex
python n16sim.py quad.hex                         # then type three numbers, for example:  1 -3 2
```
The program asks for a, b, c (integers from -10 to 10, a not 0) and prints D and the roots of
a*x^2 + b*x + c = 0 to one decimal place. For `1 -3 2` it prints `D = 1`, `x1 = 2.0`, `x2 = 1.0`.

**Play Pong**
```
python n16asm.py examples/pong.n16 -o pong.hex
python n16display.py pong.hex                     # opens the 768x768 game window
```
Controls: **W / Up** and **S / Down** move your paddle, **Space** starts a new game, **Esc** closes the window.
First to 5 points wins. Hitting the ball with the tip of your paddle sends it at a steep angle the CPU cannot follow.

**Run the tests and the demo**
```
python -m unittest discover -v                    # all 112 tests (about 12 seconds)
python demo.py                                    # proof-of-concept demo of the whole toolchain
```

## The tools

| Command | Option | Meaning |
|---|---|---|
| `n16asm.py SRC` | `-o OUT.hex` | output file (default: `SRC` with a `.hex` extension) |
| | `-l FILE` | also write a listing (address, machine word, line number, source) |
| `n16sim.py PROG.hex` | `--input "1 2 3"` | integers for `IN` (default: read from stdin; a prompt is shown before it waits) |
| | `--max-steps N` | step limit, default 1,000,000 |
| | `--trace` | print every executed instruction and the registers to stderr |
| | `--dump` | print the final registers and flags to stderr |
| `n16display.py PROG.hex` | `--scale N` | window pixels per N16 pixel (default 16; use 12 for a smaller window) |
| | `--fps N` | frames per second (default 30) |
| | `--snapshot N` | no window: run N frames and print the screen as text |

Exit codes: `0` success, `1` assembly or runtime error, `2` unreadable file or bad `.hex`.

`n16sim.py` is for programs that finish (including ones that ask for input). A display program such as Pong loops forever, so the simulator stops it
with `E_STEP_LIMIT`. Use `n16display.py` for those.

## The language at a glance

**Programming model**

- **Word:** 16 bits, two's complement; arithmetic wraps modulo 2^16.
- **Registers:** `R0`-`R7`, all general purpose. `SP` is an alias for `R7` and starts at `0xFFFF`. `PC` starts at 0.
- **Flags:** Z (zero), N (negative), C (carry; after a subtraction, C=1 means no borrow), V (signed overflow).
- **Memory:** 65,536 words, word-addressed, code and data in the same space, zero-filled at start.
- **Stack:** grows downward. `PUSH` decrements `SP` then stores; `POP` loads then increments `SP`.
- **Execution:** fetch, decode, execute, until `HLT` or an error.

**Instruction formats** (bits 15 to 0; the top 4 bits are always the opcode)

| Format | Layout | Used by |
|---|---|---|
| R | opcode 4 · rd 3 · rs 3 · rt 3 · func 3 | `ADD SUB AND OR XOR SHL SHR NOT`, `CMP` |
| I6 | opcode 4 · rd 3 · rs 3 · imm 6 | `ADDI LD ST` |
| I9 | opcode 4 · rd or cond 3 · imm 9 | `LDI`, branches |
| J | opcode 4 · addr 12 | `CALL` |
| Z | opcode 4 · register or zeros · rest zeros | `RET PUSH POP IN OUT OUTC HLT NOP` |

Every unused bit must be 0, or the simulator stops with `E_ILLEGAL`. Of the 65,536 possible words, exactly 27,819
are legal instructions.

**Instructions** (29 in total)

| Opcode | Instruction | Meaning | Flags |
|---|---|---|---|
| 0x0 | `ADD rd, rs, rt` | rd = rs + rt | Z N C V |
| 0x0 | `SUB rd, rs, rt` | rd = rs - rt | Z N C V |
| 0x0 | `AND` `OR` `XOR rd, rs, rt` | bitwise operations | Z N (C=V=0) |
| 0x0 | `SHL` `SHR rd, rs, rt` | shift left / logical shift right by `rt & 15` | Z N C (V=0) |
| 0x0 | `NOT rd, rs` | rd = ~rs | Z N (C=V=0) |
| 0x1 | `ADDI rd, rs, imm` | rd = rs + imm, imm in -32..31 | Z N C V |
| 0x2 | `LDI rd, imm` | rd = imm, imm in -256..255 | none |
| 0x3 | `LD rd, [rs+imm]` | rd = memory[rs + imm], imm in -32..31 | none |
| 0x4 | `ST rd, [rs+imm]` | memory[rs + imm] = rd | none |
| 0x5 | `Bcc label` | branch if the condition holds (range -256..255 words) | none |
| 0x6 | `CMP rs, rt` | compute rs - rt, keep only the flags | Z N C V |
| 0x7 | `CALL label` | push the return address, jump (address 0..4095) | none |
| 0x8 | `RET` | pop the return address into PC | none |
| 0x9 / 0xA | `PUSH rd` / `POP rd` | push / pop a register | none |
| 0xB | `IN rd` | read the next input integer | none |
| 0xC | `OUT rd` | print rd as a signed decimal and a newline | none |
| 0xD | `OUTC rd` | print the character with code `rd & 0xFF` | none |
| 0xE | `HLT` | stop (exit code 0) | none |
| 0xF | `NOP` | do nothing | none |

`MOV rd, rs` is a pseudo-instruction that assembles to `ADDI rd, rs, 0`.

**Branch conditions** (the `Bcc` mnemonics)

| `BR` | `BEQ` | `BNE` | `BLT` | `BGE` | `BHS` | `BLO` |
|---|---|---|---|---|---|---|
| always | Z=1 | Z=0 | N≠V (signed <) | N=V (signed ≥) | C=1 (unsigned ≥) | C=0 (unsigned <) |

Branch offsets are relative to the next instruction. A branch tests the flags left by the most recent instruction
that sets them (see the Flags column above); `LDI`, `LD`, `ST` and the branches leave the flags alone.

**Source syntax**

```
[label:] MNEMONIC operand, operand    ; comment
```

- Mnemonics and registers are not case-sensitive; labels are.
- Numbers: decimal (`12`), hex (`0x1F`), binary (`0b101`), character (`'A'`).
- Memory operands: `[R2]`, `[R2+4]`, `[R2-4]`.
- Directives: `.word v1, v2, ...` (raw words) and `.equ NAME, value` (a named constant, defined before use).

**Example**

```
        LDI  R1, 0          ; sum
        LDI  R2, 10         ; counter
loop:   ADD  R1, R1, R2
        ADDI R2, R2, -1     ; sets Z when the counter reaches 0
        BNE  loop
        OUT  R1             ; prints 55
        HLT
```
assembles to `2200 240A 0250 14BF 55FD C200 E000`. Compare `addi $t0, $t0, 1` in MIPS (`0x21080001`) with
`ADDI R1, R1, 1` in N16 (`0x1241`).

## Display and keyboard

The display and keyboard are **memory-mapped**: a program uses the ordinary `LD` and `ST` instructions on special
addresses, so no new instructions or encodings were needed.

| Address | Name | Use |
|---|---|---|
| `0xF000`-`0xF8FF` | display | 48x48 pixels, one word each. Pixel (x, y) is at `0xF000 + y*48 + x`. The colour is the low 4 bits. |
| `0xEFFF` | KEYS | `LD` it to read the keys currently held (writes are ignored). |
| `0xEFFE` | FRAME | `ST` anything to show the screen and wait for the next tick (30 per second). |

- **Key bits:** 1 up (W or Up arrow), 2 down (S or Down arrow), 4 left (A or Left arrow), 8 right (D or Right arrow),
  16 action (Space or Enter). Held keys add together.
- **Colours:** 0 black, 1 white, 2 red, 3 green, 4 blue, 5 yellow, 6 cyan, 7 magenta, 8 grey, 9 orange, 10 purple,
  11 brown, 12 light green, 13 light blue, 14 light yellow, 15 light grey.

Setting up and using the display from assembly:

```
        LDI  R6, -1
        LDI  R0, 12
        SHL  R6, R6, R0         ; R6 = 0xF000: -1 is 0xFFFF, shifted left 12 bits
        LDI  R1, 1
        ST   R1, [R6+5]         ; make the 6th pixel of the top row white
        LD   R5, [R6-1]         ; R5 = keys held
        ST   R0, [R6-2]         ; show the frame
```

Test a key with `AND` and `BEQ`: `AND` sets Z when the key's bit is not set, and `BEQ` branches when Z is set.
See `docs/DISPLAY.md` for the full explanation.

**Pong settings.** The top of `examples/pong.n16` has four named speed settings. Change one, re-assemble, and run again.

| Setting | Default | Meaning |
|---|---|---|
| `BALL_MASK` | 1 | the ball moves every 2nd frame (0 = every frame, 3 = every 4th) |
| `CPU_EVERY` | 2 | the CPU paddle moves 1 row every 2 frames |
| `UPSTEP` / `DNSTEP` | -2 / 2 | rows your paddle moves per frame while a key is held |

The Pong tests check the default values, so a few of them will fail if you change a setting.

## Error messages

Assembler errors look like `file:line: error: E_CODE: message`. The assembler reports every error in the file.
Runtime errors look like `runtime error: E_CODE at PC=0xNNNN: message`.

| Assembler | Cause |
|---|---|
| `E_UNKNOWN_OP` | unknown mnemonic or directive |
| `E_OPERAND_COUNT` | wrong number of operands |
| `E_BAD_REG` | invalid register such as `R8` |
| `E_IMM_RANGE` | immediate out of range for the instruction |
| `E_UNDEF_LABEL` / `E_DUP_LABEL` | label not defined / defined twice |
| `E_BRANCH_RANGE` / `E_CALL_RANGE` | target too far for a branch / above address 4095 for `CALL` |
| `E_SYNTAX` | malformed line |
| `E_PROGRAM_SIZE` | more than 65,536 words |

| Simulator | Cause |
|---|---|
| `E_ILLEGAL` | the word is not a legal instruction (reserved bits set, or reserved condition) |
| `E_INPUT_EMPTY` / `E_INPUT_BAD` | `IN` with no input left / input that is not an integer |
| `E_STEP_LIMIT` | more than the step limit executed (possible infinite loop) |
| `E_PC_RANGE` | PC left memory |

## Tests

`python -m unittest discover -v` runs **112 tests** and ends with `OK`.

- `tests/test_n16.py` (64 tests): every instruction's encoding and immediate limits, flags, every branch condition
  checked against a Python reference, stack, memory and I/O behaviour, all error codes, command-line exit codes, the
  three example programs end to end, and an exhaustive check that all 65,536 possible words disassemble and
  reassemble to themselves.
- `tests/test_quadratic.py` (13 tests): the quadratic solver on hand-worked answers and edge cases, invalid input
  (out-of-range values, `a = 0`, missing or non-numeric input), the typed-input prompt, and **all 8,820 valid
  inputs**, each checked against a Python copy of the algorithm and against the true roots (error under 0.1).
- `tests/test_display.py` (35 tests): the display and keyboard registers, the frame pacing, and Pong played frame by
  frame without a window: drawing, ball and paddle speeds, paddle limits, wall bounces, paddle angles, tip shots
  against the CPU, scoring, win screens, restart, and a rally that stays inside the court.

The display window code is tested against a stand-in for `tkinter`; opening a real window is checked by running
`n16display.py` and playing the game. Recorded results are in `results/`.

## Project files

```
n16asm.py                 assembler command
n16sim.py                 simulator command
n16display.py             display window (or --snapshot text mode)
demo.py                   proof-of-concept demo of the whole toolchain
n16/isa.py                encodings, decoder, disassembler, memory map (shared by every tool)
n16/assembler.py          two-pass assembler
n16/simulator.py          simulator, hex loader, display and keyboard registers
n16/display.py            framebuffer and text-rendering helpers
examples/                 sum.n16, max.n16, mul.n16, quad.n16, pong.n16
tests/                    test_n16.py, test_display.py, test_quadratic.py
docs/DISPLAY.md           display, keyboard, and Pong in detail
results/                  test_results.txt, demo_output.txt
```

## Design decisions and limitations

Beyond the original design, the implementation adds the `MOV` pseudo-instruction, accepts numeric branch and `CALL`
targets as absolute addresses, defines `PUSH SP` (pushes the old value) and `POP SP` (loads SP from the stack), and
leaves PC on the `HLT` instruction. The display and keyboard are an extension to the specification.

Limitations: the small immediates make large constants awkward (loading `0xF000` takes three instructions); there is
no multiply or divide (Pong builds `y*48` from adds); all 16 opcodes are used, so new instructions would need a new
format; game speed is set by the host and not by the program; keyboard input reports the keys held right now, with
no key queue. Ideas for future work: a load-upper-immediate instruction, a multiply, sound, and a smarter CPU opponent.

## Sources and collaboration

The N16 design, the Python implementation, the tests, Pong, the quadratic solver, and the documentation were
developed with AI assistance (Claude, Anthropic). I directed the project, ran the tests, played and tuned the game,
and reviewed the results. MIPS course materials and the MARS bitmap display were the reference for the comparison,
and the Python 3 standard library documentation was used for the tools.
