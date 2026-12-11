# N16 display, keyboard, and Pong

N16 has a 48x48 colour display and a keyboard register. Both are **memory-mapped**: a program uses the
ordinary `LD` and `ST` instructions at special addresses, so the instruction set and encodings did not change.

## Memory map

| Address | Name | Access | Meaning |
|---|---|---|---|
| `0xEFFE` | FRAME | write | Show the current screen and wait for the next tick (30 per second). Any value works. |
| `0xEFFE` | FRAME | read | Number of frames shown so far (mod 65,536). |
| `0xEFFF` | KEYS | read | Bitmask of keys currently held. Writes are ignored. |
| `0xF000`-`0xF8FF` | display | read/write | 2,304 words, one per pixel. Pixel (x, y) is the word at `0xF000 + y*48 + x`. Colour = word & 0xF. |

KEYS bits: `1` up (W or Up arrow), `2` down (S or Down arrow), `4` left (A or Left), `8` right (D or Right),
`16` action (Space or Enter).

Colours (word & 0xF): 0 black, 1 white, 2 red, 3 green, 4 blue, 5 yellow, 6 cyan, 7 magenta, 8 grey,
9 orange, 10 purple, 11 brown, 12 light green, 13 light blue, 14 light yellow, 15 light grey.

The stack starts at `0xFFFF` and grows down, so it stays far from this region unless a program nests
thousands of calls.

## Using it from assembly

`LDI` only reaches -256..255 and `LD`/`ST` offsets are -32..31, so the I/O page is placed so that **one base
register** reaches the I/O registers and the first rows of pixels: with `R6 = 0xF000`, `[R6-2]` is FRAME,
`[R6-1]` is KEYS, and `[R6+n]` is pixel n for n up to 31.

```
        LDI  R6, -1
        LDI  R0, 12
        SHL  R6, R6, R0         ; R6 = 0xF000
        LDI  R1, 1
        ST   R1, [R6+0]         ; pixel (0,0) = white
        LD   R2, [R6-1]         ; R2 = keys held
        ST   R0, [R6-2]         ; show the frame and wait for the next tick
```

To set pixel (x, y) in general, compute `address = base + y*48 + x`. There is no multiply instruction, so
`pong.n16` builds `y*48` from adds: `3y`, then four doublings (`ADD R3,R3,R3`).

## Running

```
python n16asm.py examples/pong.n16 -o pong.hex
python n16display.py pong.hex                  # opens the window (needs tkinter)
python n16display.py pong.hex --snapshot 60    # no window: run 60 frames, print the screen as text
```

Options: `--scale N` (window pixels per N16 pixel, default 16, so the window is 768x768) and `--fps N` (default 30).
Use `--scale 12` for a smaller window on a small screen. Esc closes the window.
The window uses `tkinter`, which ships with the standard Windows and macOS Python installers. If it is missing,
the program says so and `--snapshot` still works.

Running a display program with `n16sim.py` (no window) works but stops at the step limit, because games loop forever.

## Pong (`examples/pong.n16`, 251 words)

You are the left paddle; the CPU is the right one. **W / Up** and **S / Down** move your paddle, first to 5 points
wins, and **Space** starts a new game. Points show as pixels in the top row (green for you, red for the CPU). The
whole screen turns green when you win and red when you lose.

**Speeds** (at 30 frames per second):

| | Default | Setting at the top of `pong.n16` |
|---|---|---|
| Ball | moves every 2nd frame (15 pixels per second) | `BALL_MASK`: 0 = every frame, 1 = every 2nd, 3 = every 4th |
| Your paddle | 2 rows per frame while a key is held | `UPSTEP` / `DNSTEP` |
| CPU paddle | 1 row every 2 frames | `CPU_EVERY` |

Change a setting, re-assemble, and run again.

**Angles.** Where the ball hits your paddle sets its angle: the middle row sends it straight, the next rows send it
at a gentle angle, and the two tip rows send it at a steep angle. The CPU keeps up with the gentle angles, but not
with steep shots, so tip shots win points. The CPU hits near the middle of its paddle, so a rally that you never angle
can go on forever.

How it works, in terms of the language:

- **Registers:** `R6` = display base / I/O page, `R5` = `0x4000` (game variables), `R7` = stack pointer, `R0`-`R4` scratch.
- **Variables** (words at `0x4000 + n`): ball x, y, dx, dy, both paddle rows, both scores, and two frame counters.
- **Data table:** `dytab`, seven `.word` values holding the ball's new dy for each paddle row, read with `LD`.
  It sits at the start of the program (after a `BR start`) so its address fits in `LDI`'s 9-bit range.
- **Subroutines** (`CALL`/`RET`): `plot` (set a pixel), `clear` (fill the screen), `dpad` (draw a paddle), `dline` (centre line),
  `hit` (paddle collision), `serve`, `waitf` (pause).
- **Walls:** the ball reflects (`y = 4 - y` at the top, `y = 94 - y` at the bottom) so fast shots bounce correctly.
- **Speed:** each frame takes about 1,700 instructions (the first takes about 9,000 to clear the screen).

## Tests

`tests/test_display.py` has 35 tests: the memory-mapped registers, `run_frame`, the text snapshot, and Pong played
frame by frame without a window (drawing, ball and paddle speeds, paddle limits, wall bounces including steep shots,
paddle angles, tip shots versus ordinary shots against the CPU, scoring, win screens, restart, an idle player losing,
and a rally that stays inside the court). The window code's logic (key handling, drawing, error and halt titles)
is tested against a stand-in for tkinter; opening a real window is not covered by the automated tests.

## Limitations and future work

- The display is 48x48 with one word per pixel, which is simple but wastes memory.
- Loading a large constant such as `0xF000` takes three instructions, and addressing a pixel needs a multiply built
  from adds. A "load upper immediate" instruction and a multiply would help, but all 16 opcodes are in use, so they
  would need a new format.
- Game speed is set by the host (30 frames per second by default), not by the program.
- Keyboard input is "which keys are held right now," with no key queue or text entry.
- The CPU opponent is simple: it follows the ball and has no randomness.
