"""Tests for the memory-mapped display/keyboard and the Pong example.

Run from the project root:  python -m unittest discover -v
The game is driven frame by frame with Sim.run_frame(), so no window is needed.
"""

import contextlib
import io
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import n16display  # noqa: E402
from n16 import assemble, Sim, SimError  # noqa: E402
from n16.display import PALETTE, ascii_frame, framebuffer, pixel  # noqa: E402
from n16.isa import (DISPLAY_BASE, DISPLAY_H, DISPLAY_W, IO_FRAME, IO_KEYS,  # noqa: E402
                     KEY_ACTION, KEY_DOWN, KEY_UP, KEY_LEFT)

PONG = (ROOT / "examples" / "pong.n16").read_text()


def setting(name):
    """Value of a `.equ NAME, value` speed setting at the top of pong.n16."""
    return int(re.search(r"\.equ\s+%s\s*,\s*(-?\d+)" % name, PONG).group(1))


# The tests read the speeds from the game, so they keep passing when the speeds are changed.
BALL_MASK = setting("BALL_MASK")       # the ball moves when (frame count & mask) == 0
BALL_PERIOD = BALL_MASK + 1            # so it moves once every BALL_PERIOD frames (masks 0, 1, 3, 7)
CPU_EVERY = setting("CPU_EVERY")       # the CPU paddle moves 1 row every CPU_EVERY frames
UPSTEP = setting("UPSTEP")             # rows the player's paddle moves per frame
DNSTEP = setting("DNSTEP")

# Whether the CPU paddle keeps pace with the ball (one row per ball move). The "game balance" tests
# (the CPU returns ordinary shots but not tip shots, and so on) only make sense in that case.
KEEPS_PACE = CPU_EVERY == BALL_PERIOD
balance_test = unittest.skipUnless(KEEPS_PACE, "game balance is only checked when CPU_EVERY matches the ball speed")

BASE = 0x4000                       # where pong.n16 keeps its variables
OFF = dict(BX=0, BY=1, DX=2, DY=3, P1=4, P2=5, S1=6, S2=7, TICK=8, CPUC=9)
DY_BY_ROW = [-2, -1, -1, 0, 1, 1, 2]   # ball dy after hitting paddle row 0..6

# Loads R6 = 0xF000 (display base / I/O page) the same way pong.n16 does.
PRELUDE = "LDI R6,-1\nLDI R0,12\nSHL R6,R6,R0\n"


def asm(src):
    res = assemble(src)
    assert res.ok, [d.format() for d in res.errors]
    return res.words


class Game:
    """Pong running in a headless simulator, with helpers to read and poke its variables."""

    def __init__(self):
        self.sim = Sim(asm(PONG))

    def get(self, name):
        v = self.sim.mem[BASE + OFF[name]]
        return v - 0x10000 if v & 0x8000 else v

    def set(self, **kw):
        for name, v in kw.items():
            self.sim.mem[BASE + OFF[name]] = v & 0xFFFF

    def frame(self, keys=0):
        self.sim.keys = keys
        assert self.sim.run_frame(), "program did not present a frame"

    def frames(self, n, keys=0):
        for _ in range(n):
            self.frame(keys)

    def warm(self):
        """Run until the first full game-loop frame has been drawn."""
        while self.get("TICK") < 1:
            self.frame()

    def ball_moves_next_frame(self):
        return ((self.get("TICK") + 1) & BALL_MASK) == 0

    def ready(self):
        """Warm up, then make sure the NEXT frame is one where the ball moves."""
        self.warm()
        while not self.ball_moves_next_frame():
            self.frame()

    def ball_step(self, keys=0):
        """Run frames until the ball has moved exactly once."""
        while not self.ball_moves_next_frame():
            self.frame(keys)
        self.frame(keys)

    def tracker_keys(self):
        """Keys of a player who keeps the paddle centred on the ball."""
        centre, by = self.get("P1") + 3, self.get("BY")
        return KEY_UP if by < centre - 1 else (KEY_DOWN if by > centre + 1 else 0)

    def pixel(self, x, y):
        return pixel(self.sim, x, y)


# ------------------------------------------------------------- display / keyboard I/O
class IoTests(unittest.TestCase):
    def test_keys_register_reads_held_keys_and_ignores_writes(self):
        sim = Sim(asm(PRELUDE + "LDI R1,7\nST R1,[R6-1]\nLD R2,[R6-1]\nHLT"))
        sim.keys = KEY_UP | KEY_ACTION
        sim.run()
        self.assertEqual(sim.regs[2], 17)

    def test_frame_register_counts_presented_frames(self):
        sim = Sim(asm(PRELUDE + "LD R1,[R6-2]\nST R0,[R6-2]\nST R0,[R6-2]\nLD R2,[R6-2]\nHLT"))
        sim.run()
        self.assertEqual((sim.regs[1], sim.regs[2], sim.frame), (0, 2, 2))

    def test_display_is_ordinary_memory_one_word_per_pixel(self):
        sim = Sim(asm(PRELUDE + "LDI R1,1\nST R1,[R6+0]\nLDI R1,3\nST R1,[R6+31]\nHLT"))
        sim.run()
        self.assertEqual(sim.mem[DISPLAY_BASE], 1)
        self.assertEqual(sim.mem[DISPLAY_BASE + 31], 3)
        self.assertEqual((pixel(sim, 0, 0), pixel(sim, 31, 0)), (1, 3))
        # row 1 starts DISPLAY_W (48) words later
        sim.mem[DISPLAY_BASE + DISPLAY_W + 5] = 0x1F4   # colour = low 4 bits
        self.assertEqual(pixel(sim, 5, 1), 4)

    def test_run_frame_returns_when_a_frame_is_presented(self):
        sim = Sim(asm(PRELUDE + "ST R0,[R6-2]\nLDI R1,9\nST R0,[R6-2]\nHLT"))
        self.assertTrue(sim.run_frame())
        self.assertEqual(sim.regs[1], 0)                # stopped right after the first present
        self.assertTrue(sim.run_frame())
        self.assertEqual(sim.regs[1], 9)

    def test_run_frame_stops_at_budget_and_on_halt(self):
        sim = Sim(asm("l: BR l"))
        self.assertFalse(sim.run_frame(budget=50))
        self.assertEqual(sim.steps, 50)
        sim = Sim(asm("HLT"))
        self.assertFalse(sim.run_frame())
        self.assertTrue(sim.halted)

    def test_headless_run_ignores_frames_but_keeps_step_limit(self):
        sim = Sim(asm(PRELUDE + "l: ST R0,[R6-2]\nBR l"), max_steps=1000)
        with self.assertRaises(SimError) as cm:
            sim.run()
        self.assertEqual(cm.exception.code, "E_STEP_LIMIT")
        self.assertGreater(sim.frame, 100)

    def test_ascii_frame_is_48_by_48(self):
        sim = Sim(asm(PRELUDE + "LDI R1,1\nADDI R2,R6,31\nST R1,[R2+18]\nHLT"))   # pixel (1,1) = base+49
        sim.run()
        rows = ascii_frame(sim).splitlines()
        self.assertEqual((len(rows), {len(r) for r in rows}), (DISPLAY_H, {DISPLAY_W}))
        self.assertEqual((DISPLAY_W, DISPLAY_H), (48, 48))
        self.assertEqual(rows[1][1], "#")
        self.assertEqual(sum(r.count("#") for r in rows), 1)

    def test_memory_map_constants(self):
        self.assertEqual((DISPLAY_BASE, IO_FRAME, IO_KEYS), (0xF000, 0xEFFE, 0xEFFF))
        self.assertEqual(len(PALETTE), 16)


# ------------------------------------------------------------------------------- Pong
class PongTests(unittest.TestCase):
    def test_assembles_and_fits_in_memory_below_its_variables(self):
        self.assertLess(len(asm(PONG)), 0x4000)

    def test_first_game_frame_draws_court_paddles_and_ball(self):
        g = Game()
        g.warm()
        for y in range(21, 28):
            self.assertEqual((g.pixel(2, y), g.pixel(45, y)), (1, 1), y)
        self.assertEqual((g.pixel(2, 20), g.pixel(2, 28), g.pixel(45, 20), g.pixel(45, 28)), (0, 0, 0, 0))
        self.assertEqual(g.pixel(24, 2), 8)                          # dashed centre line
        self.assertEqual(g.pixel(24, 3), 0)
        moved = 1 if (1 & BALL_MASK) == 0 else 0                     # did the first game frame move the ball?
        ball = (24 + moved, 24 + moved)                              # served from the centre, moving +1, +1
        self.assertEqual((g.get("BX"), g.get("BY")), ball)
        self.assertEqual(g.pixel(*ball), 1)
        self.assertEqual(sum(1 for c in framebuffer(g.sim) if c == 1), 7 + 7 + 1)

    def test_ball_moves_one_pixel_diagonally_every_ball_period_frames(self):
        g = Game()
        g.ready()                                    # the very next frame moves the ball
        x0, y0 = g.get("BX"), g.get("BY")
        for n in range(1, 15):                       # stays clear of the paddles at any speed
            g.frame()
            moves = (n - 1) // BALL_PERIOD + 1       # moves on frames 1, 1+P, 1+2P, ...
            self.assertEqual((g.get("BX"), g.get("BY")), (x0 + moves, y0 + moves), n)

    def test_player_paddle_moves_at_its_set_speed_and_stops_at_the_edges(self):
        g = Game()
        g.warm()
        g.set(DX=0)                                  # keep the ball out of the way
        tops = []
        for _ in range(4):
            g.frame(KEY_UP)
            tops.append(g.get("P1"))
        self.assertEqual(tops, [21 + UPSTEP * k for k in range(1, 5)])
        g.frames(60, KEY_UP)
        self.assertEqual(g.get("P1"), 2)             # clamps at the top
        self.assertEqual([g.pixel(2, y) for y in (1, 2, 8, 9)], [0, 1, 1, 0])
        g.frames(60, KEY_DOWN)
        self.assertEqual(g.get("P1"), 41)            # clamps at the bottom
        self.assertEqual([g.pixel(2, y) for y in (1, 2, 41, 47)], [0, 0, 1, 1])

    def test_other_keys_do_not_move_the_paddle(self):
        g = Game()
        g.warm()
        g.set(DX=0)
        g.frames(5, KEY_LEFT | KEY_ACTION)
        self.assertEqual(g.get("P1"), 21)

    def test_ball_bounces_off_top_and_bottom_walls(self):
        g = Game()
        g.ready()
        g.set(DX=0, BX=24, BY=44, DY=1)
        seen = []
        for _ in range(5):
            g.ball_step()
            seen.append(g.get("BY"))
        self.assertEqual(seen, [45, 46, 47, 46, 45])
        g.set(BY=4, DY=-1)
        seen = []
        for _ in range(4):
            g.ball_step()
            seen.append(g.get("BY"))
        self.assertEqual(seen, [3, 2, 3, 4])

    def test_steep_shots_bounce_off_the_walls_correctly(self):
        g = Game()
        g.ready()
        g.set(DX=0, BY=44, DY=2)
        seen = []
        for _ in range(3):
            g.ball_step()
            seen.append((g.get("BY"), g.get("DY")))
        self.assertEqual(seen, [(46, 2), (46, -2), (44, -2)])
        g.set(BY=3, DY=-2)
        seen = []
        for _ in range(2):
            g.ball_step()
            seen.append((g.get("BY"), g.get("DY")))
        self.assertEqual(seen, [(3, 2), (5, 2)])

    def test_paddle_returns_the_ball_and_the_row_hit_sets_the_angle(self):
        for row, want_dy in enumerate(DY_BY_ROW):
            with self.subTest(row=row):
                g = Game()
                g.ready()
                g.set(BX=3, DX=-1, DY=0, BY=21 + row, P1=21)
                g.frame()
                self.assertEqual((g.get("DX"), g.get("BX"), g.get("DY")), (1, 3, want_dy))
                self.assertEqual((g.get("S1"), g.get("S2")), (0, 0))

    def test_cpu_paddle_also_returns_the_ball(self):
        g = Game()
        g.ready()
        g.set(BX=44, DX=1, DY=0, BY=33, P2=30, CPUC=0)               # the paddle's centre row (it stays put)
        g.frame()
        self.assertEqual((g.get("DX"), g.get("BX"), g.get("DY")), (-1, 44, 0))

    def test_missing_the_ball_scores_for_the_cpu(self):
        g = Game()
        g.ready()
        g.set(BX=3, DX=-1, DY=0, BY=40, P1=21)
        g.frame()
        self.assertEqual((g.get("S1"), g.get("S2")), (0, 1))
        self.assertEqual(g.pixel(42, 0), 2)                          # red score pixel
        self.assertEqual((g.get("BX"), g.get("BY")), (24, 24))       # re-served from the centre
        self.assertEqual(g.get("DX"), -1)                            # next serve goes to the player

    def test_cpu_missing_scores_for_the_player(self):
        g = Game()
        g.ready()
        g.set(BX=44, DX=1, DY=0, BY=4, P2=30, CPUC=0)
        g.frame()
        self.assertEqual((g.get("S1"), g.get("S2")), (1, 0))
        self.assertEqual(g.pixel(5, 0), 3)                           # green score pixel

    def test_cpu_paddle_follows_the_ball_at_one_row_every_cpu_every_frames(self):
        g = Game()
        g.warm()
        g.set(DX=0, DY=0, BY=40, P2=21, CPUC=0)
        g.frames(10)
        self.assertEqual(g.get("P2"), 21 + 10 // CPU_EVERY)
        g.frames(70)
        self.assertEqual(g.get("P2"), 37)                            # paddle centre (top+3) = ball row 40

    @balance_test
    def test_tip_shots_beat_the_cpu_but_ordinary_shots_do_not(self):
        outcomes = {}
        for row in range(7):
            g = Game()
            g.ready()
            g.set(BX=3, DX=-1, DY=0, BY=21 + row, P1=21, P2=21, CPUC=0)
            outcomes[row] = "?"
            for _ in range(400):
                g.frame()
                if g.get("S1") > 0:
                    outcomes[row] = "point"
                    break
                if g.get("DX") == -1 and g.get("BX") == 44:
                    outcomes[row] = "returned"
                    break
            self.assertEqual(g.get("S2"), 0)
        self.assertEqual(outcomes, {0: "point", 1: "returned", 2: "returned", 3: "returned",
                                    4: "returned", 5: "returned", 6: "point"})

    def test_first_to_five_wins_screen_fills_and_space_restarts(self):
        g = Game()
        g.ready()
        g.set(S2=4, BX=3, DX=-1, DY=0, BY=40, P1=21)
        g.frame()
        self.assertEqual(g.get("S2"), 5)
        self.assertEqual(set(framebuffer(g.sim)), {2})               # whole screen red
        g.frames(5)
        self.assertEqual(set(framebuffer(g.sim)), {2})               # stays until Space
        g.frames(3, KEY_ACTION)
        self.assertEqual((g.get("S1"), g.get("S2")), (0, 0))
        g.frames(25)                                                 # new game is running again
        self.assertEqual(g.pixel(42, 0), 0)
        self.assertGreaterEqual(g.get("TICK"), 1)
        self.assertEqual(g.pixel(2, 21), 1)

    def test_player_win_turns_the_screen_green(self):
        g = Game()
        g.ready()
        g.set(S1=4, BX=44, DX=1, DY=0, BY=4, P2=30, CPUC=0)
        g.frame()
        self.assertEqual((g.get("S1"), set(framebuffer(g.sim))), (5, {3}))

    @balance_test
    def test_an_idle_player_loses_to_the_cpu(self):
        g = Game()
        for _ in range(5000):
            g.frame()
            if 5 in (g.get("S1"), g.get("S2")):
                break
        self.assertEqual((g.get("S1"), g.get("S2")), (0, 5))
        self.assertEqual(set(framebuffer(g.sim)), {2})

    @balance_test
    def test_a_centred_player_and_the_cpu_rally_without_leaving_the_court(self):
        g = Game()
        cpu_returns, prev_dx = 0, None
        for n in range(1, 3000):
            g.frame(g.tracker_keys())
            if g.get("TICK") > 0:
                self.assertTrue(2 <= g.get("BY") <= 47, (n, g.get("BY")))
                self.assertTrue(3 <= g.get("BX") <= 44 or g.get("BX") == 24, (n, g.get("BX")))
                self.assertTrue(2 <= g.get("P1") <= 41 and 2 <= g.get("P2") <= 41)
            dx = g.get("DX")
            if prev_dx == 1 and dx == -1 and g.get("BX") == 44:
                cpu_returns += 1
            prev_dx = dx
        self.assertEqual((g.get("S1"), g.get("S2")), (0, 0))
        self.assertGreaterEqual(cpu_returns, 3000 // (200 * BALL_PERIOD))   # about 15 at the fastest ball speed

    def test_a_frame_needs_far_fewer_steps_than_the_per_frame_budget(self):
        g = Game()
        g.warm()
        before = g.sim.steps
        g.frames(20)
        self.assertLess((g.sim.steps - before) / 20, 3500)


# ---------------------------------------------------------------------- command line
class DisplayCliTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.hex = Path(self.tmp.name) / "pong.hex"
        r = subprocess.run([sys.executable, str(ROOT / "n16asm.py"), str(ROOT / "examples/pong.n16"),
                            "-o", str(self.hex)], capture_output=True, text=True, cwd=str(ROOT))
        self.assertEqual(r.returncode, 0, r.stderr)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "n16display.py"), *map(str, args)],
                              capture_output=True, text=True, cwd=str(ROOT))

    def test_snapshot_prints_the_screen_as_text(self):
        r = self.run_cli(self.hex, "--snapshot", 25)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = r.stdout.splitlines()
        self.assertEqual((len(rows), {len(x) for x in rows}), (48, {48}))
        self.assertEqual([rows[y][2] for y in range(48)].count("#"), 7)      # left paddle
        self.assertEqual([rows[y][45] for y in range(48)].count("#"), 7)     # right paddle

    def test_missing_and_bad_files_exit_with_2(self):
        self.assertEqual(self.run_cli(Path(self.tmp.name) / "nope.hex", "--snapshot", 1).returncode, 2)
        bad = Path(self.tmp.name) / "bad.hex"
        bad.write_text("ZZZZ\n")
        self.assertEqual(self.run_cli(bad, "--snapshot", 1).returncode, 2)

    def test_runtime_error_in_snapshot_mode(self):
        hexf = Path(self.tmp.name) / "ill.hex"
        hexf.write_text("F001\n")
        r = self.run_cli(hexf, "--snapshot", 1)
        self.assertEqual(r.returncode, 1)
        self.assertIn("E_ILLEGAL", r.stderr)


# ------------------------------------------------------------ window code (stand-in tkinter)
class FakeCanvas:
    def __init__(self, root, **kw):
        self.fills = {}
        self.n = 0

    def pack(self):
        pass

    def create_rectangle(self, *a, **kw):
        self.n += 1
        self.fills[self.n] = kw["fill"]
        return self.n

    def itemconfig(self, item, **kw):
        self.fills[item] = kw["fill"]


class FakeRoot:
    def __init__(self):
        self.titles, self.scheduled, self.binds = [], {}, {}
        self.destroyed, self._id = False, 0

    def title(self, text):
        self.titles.append(text)

    def resizable(self, *a):
        pass

    def bind(self, event, fn):
        self.binds[event] = fn

    def protocol(self, *a):
        pass

    def after(self, ms, fn):
        self._id += 1
        self.scheduled[self._id] = fn
        return self._id

    def after_cancel(self, ident):
        self.scheduled.pop(ident, None)

    def destroy(self):
        self.destroyed = True


class FakeTk:
    Tk = FakeRoot
    Canvas = FakeCanvas


class Event:
    def __init__(self, keysym):
        self.keysym = keysym


class WindowLogicTests(unittest.TestCase):
    """Checks the window code's own logic. A real window needs a desktop with tkinter,
    so these use a stand-in for tkinter; open the window yourself to see it for real."""

    def make(self):
        return n16display.App(FakeTk, Sim(asm(PONG)), scale=8, fps=30)

    def test_creates_one_cell_per_pixel_and_draws_changes(self):
        app = self.make()
        self.assertEqual(len(app.cells), DISPLAY_W * DISPLAY_H)
        for _ in range(25):
            app.tick()
        white = [i for i, c in app.canvas.fills.items() if c == PALETTE[1]]
        self.assertEqual(len(white), 15)                             # two paddles (7 each) + ball
        self.assertIn("running", app.root.titles[-1])

    def test_key_press_and_release_set_the_key_bits(self):
        app = self.make()
        app.on_press(Event("w"))
        self.assertEqual(app.sim.keys, KEY_UP)
        app.on_press(Event("Space"))
        self.assertEqual(app.sim.keys, KEY_UP)                       # 'Space' is not a keysym: ignored
        app.on_press(Event("space"))
        self.assertEqual(app.sim.keys, KEY_UP | KEY_ACTION)
        app.on_release(Event("w"))
        self.assertEqual(app.sim.keys, KEY_UP | KEY_ACTION)          # release is delayed...
        for fn in list(app.root.scheduled.values()):
            fn()                                                     # ...until the timer fires
        self.assertEqual(app.sim.keys, KEY_ACTION)

    def test_auto_repeat_release_press_pair_keeps_the_key_held(self):
        app = self.make()
        app.on_press(Event("Up"))
        app.on_release(Event("Up"))
        app.on_press(Event("Up"))                                    # cancels the pending release
        for fn in list(app.root.scheduled.values()):
            fn()
        self.assertEqual(app.sim.keys, KEY_UP)

    def test_escape_closes_the_window_and_capitals_work(self):
        app = self.make()
        app.on_press(Event("S"))
        self.assertEqual(app.sim.keys, KEY_DOWN)
        app.on_press(Event("Escape"))
        self.assertTrue(app.root.destroyed)

    def test_runtime_error_is_reported_and_stops_the_program(self):
        app = n16display.App(FakeTk, Sim([0xF001]), scale=4, fps=30)
        with contextlib.redirect_stderr(io.StringIO()):              # the app also prints the error
            app.tick()
        self.assertIn("error", app.root.titles[-1])
        self.assertEqual(app.error.code, "E_ILLEGAL")

    def test_halted_program_shows_halted(self):
        app = n16display.App(FakeTk, Sim(asm("HLT")), scale=4, fps=30)
        app.tick()
        self.assertIn("halted", app.root.titles[-1])


if __name__ == "__main__":
    unittest.main()
