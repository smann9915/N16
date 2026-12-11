#!/usr/bin/env python3
"""n16display: run an assembled N16 program with a 48x48 display window and keyboard input.

    python n16display.py pong.hex                 open the window
    python n16display.py pong.hex --snapshot 60   no window: run 60 frames, print the screen as text

Keys: W / Up, S / Down, A / Left, D / Right, Space / Enter. Esc closes the window.
Exit codes: 0 = normal, 1 = runtime error, 2 = bad usage or bad file.
"""
import argparse
import sys

from n16 import Sim, SimError, load_hex
from n16.display import PALETTE, ascii_frame, framebuffer
from n16.isa import (DISPLAY_W, DISPLAY_H, KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT,
                     KEY_ACTION)

KEYMAP = {"w": KEY_UP, "Up": KEY_UP, "s": KEY_DOWN, "Down": KEY_DOWN,
          "a": KEY_LEFT, "Left": KEY_LEFT, "d": KEY_RIGHT, "Right": KEY_RIGHT,
          "space": KEY_ACTION, "Return": KEY_ACTION}
FRAME_BUDGET = 100_000          # most instructions run between two presented frames


def key_name(event):
    k = event.keysym
    return k.lower() if len(k) == 1 else k


class App:
    """The window. `tk` is the tkinter module (passed in so it can be replaced in tests)."""

    def __init__(self, tk, sim, scale=16, fps=30):
        self.sim = sim
        self.period = max(1, 1000 // fps)
        self.error = None
        self.printed = 0
        self.down = set()               # keys currently held
        self.pending = {}               # key -> scheduled release (hides X11 auto-repeat flicker)
        self.root = tk.Tk()
        self.root.title("N16 display")
        self.root.resizable(False, False)
        size_w, size_h = DISPLAY_W * scale, DISPLAY_H * scale
        self.canvas = tk.Canvas(self.root, width=size_w, height=size_h,
                                bg=PALETTE[0], highlightthickness=0)
        self.canvas.pack()
        self.cells = []
        for y in range(DISPLAY_H):
            for x in range(DISPLAY_W):
                self.cells.append(self.canvas.create_rectangle(
                    x * scale, y * scale, (x + 1) * scale, (y + 1) * scale,
                    fill=PALETTE[0], width=0))
        self.shown = [0] * (DISPLAY_W * DISPLAY_H)
        self.root.bind("<KeyPress>", self.on_press)
        self.root.bind("<KeyRelease>", self.on_release)
        self.root.protocol("WM_DELETE_WINDOW", self.root.destroy)

    # ---- keyboard
    def sync_keys(self):
        bits = 0
        for k in self.down:
            bits |= KEYMAP[k]
        self.sim.keys = bits

    def on_press(self, event):
        k = key_name(event)
        if k == "Escape":
            self.root.destroy()
            return
        if k in KEYMAP:
            if k in self.pending:
                self.root.after_cancel(self.pending.pop(k))
            self.down.add(k)
            self.sync_keys()

    def on_release(self, event):
        k = key_name(event)
        if k in KEYMAP:
            self.pending[k] = self.root.after(30, lambda: self.release(k))

    def release(self, k):
        self.pending.pop(k, None)
        self.down.discard(k)
        self.sync_keys()

    # ---- running and drawing
    def flush_output(self):
        out = self.sim.out
        if len(out) > self.printed:
            sys.stdout.buffer.write(bytes(out[self.printed:]))
            sys.stdout.buffer.flush()
            self.printed = len(out)

    def draw(self):
        for i, c in enumerate(framebuffer(self.sim)):
            if c != self.shown[i]:
                self.canvas.itemconfig(self.cells[i], fill=PALETTE[c])
                self.shown[i] = c

    def tick(self):
        sim = self.sim
        if not sim.halted and self.error is None:
            try:
                sim.run_frame(FRAME_BUDGET)
            except SimError as e:
                self.error = e
                print(e, file=sys.stderr)
        self.flush_output()
        self.draw()
        state = "error" if self.error else ("halted" if sim.halted else "running")
        self.root.title("N16 display - %s (frame %d)" % (state, sim.frame))
        self.root.after(self.period, self.tick)

    def run(self):
        self.root.after(self.period, self.tick)
        self.root.mainloop()
        return 1 if self.error else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="n16display", description="N16 display window")
    ap.add_argument("program", help=".hex file produced by n16asm")
    ap.add_argument("--scale", type=int, default=16, help="window pixels per N16 pixel (default 16)")
    ap.add_argument("--fps", type=int, default=30, help="frames per second (default 30)")
    ap.add_argument("--snapshot", type=int, metavar="N",
                    help="no window: run N frames and print the display as text")
    args = ap.parse_args(argv)

    try:
        with open(args.program, encoding="ascii") as f:
            words = load_hex(f.read())
    except (OSError, ValueError, UnicodeDecodeError) as e:
        msg = e.strerror if isinstance(e, OSError) else e
        print("n16display: cannot load %s: %s" % (args.program, msg), file=sys.stderr)
        return 2

    sim = Sim(words)

    if args.snapshot is not None:
        try:
            for _ in range(args.snapshot):
                if not sim.run_frame(FRAME_BUDGET):
                    break
        except SimError as e:
            print(e, file=sys.stderr)
            return 1
        print(ascii_frame(sim))
        return 0

    try:
        import tkinter as tk
    except ImportError:
        print("n16display: this Python has no tkinter, so the window cannot open.\n"
              "Use --snapshot N to print the display as text instead.", file=sys.stderr)
        return 2
    return App(tk, sim, args.scale, args.fps).run()


if __name__ == "__main__":
    sys.exit(main())
