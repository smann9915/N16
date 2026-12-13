"""Tests for examples/quad.n16 (the quadratic formula solver) and prompt-before-input in n16sim.

Run from the project root:  python -m unittest discover -v
"""

import io
import math
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import n16sim  # noqa: E402
from n16 import Sim, SimError, assemble, to_hex  # noqa: E402

SOURCE = (ROOT / "examples" / "quad.n16").read_text()
WORDS = assemble(SOURCE).words

TITLE = "Quadratic solver: a*x^2 + b*x + c = 0\n"
PROMPT = "Enter a b c (integers -10..10, a not 0): "
BAD = "Bad input: need a, b, c in -10..10 and a not 0\n"


def solve(*inputs):
    """Run the solver on the given input tokens and return the finished simulator."""
    sim = Sim(WORDS, [str(v) for v in inputs])
    sim.run()
    return sim


def reference(a, b, c):
    """The same algorithm in Python: integer square root of 100*D, rounded division, tenths."""
    d = b * b - 4 * a * c
    head = "D = %d\n" % d
    if d < 0:
        return head + "No real roots\n"
    s, nb, den = math.isqrt(100 * d), -10 * b, 2 * a

    def rdiv(n, m):
        q, r = divmod(abs(n), abs(m))
        if 2 * r >= abs(m):
            q += 1
        return -q if (n < 0) != (m < 0) else q

    def tenths(v):
        whole, frac = divmod(abs(v), 10)
        return "%s%d.%d\n" % ("-" if v < 0 else "", whole, frac)

    if d == 0:
        return head + "x = " + tenths(rdiv(nb, den))
    return head + "x1 = " + tenths(rdiv(nb + s, den)) + "x2 = " + tenths(rdiv(nb - s, den))


class QuadraticExamples(unittest.TestCase):
    """Hand-worked answers (not computed by the reference function above)."""

    CASES = [
        ((1, -3, 2), "D = 1\nx1 = 2.0\nx2 = 1.0\n"),                  # two whole-number roots
        ((1, 0, -2), "D = 8\nx1 = 1.4\nx2 = -1.4\n"),                 # irrational roots
        ((1, 2, 1), "D = 0\nx = -1.0\n"),                             # one repeated root
        ((1, 2, 5), "D = -16\nNo real roots\n"),                      # negative discriminant
        ((2, 3, -2), "D = 25\nx1 = 0.5\nx2 = -2.0\n"),                # a other than 1, fraction
        ((-1, 0, 4), "D = 16\nx1 = -2.0\nx2 = 2.0\n"),                # negative a
        ((1, 0, 0), "D = 0\nx = 0.0\n"),                              # root of zero is not "-0.0"
        ((1, -10, 0), "D = 100\nx1 = 10.0\nx2 = 0.0\n"),              # c = 0
        ((10, 0, -10), "D = 400\nx1 = 1.0\nx2 = -1.0\n"),             # large a
        ((10, 10, -10), "D = 500\nx1 = 0.6\nx2 = -1.6\n"),            # largest possible discriminant
    ]

    def test_title_prompt_and_answers(self):
        for inputs, answer in self.CASES:
            with self.subTest(inputs=inputs):
                self.assertEqual(solve(*inputs).text, TITLE + PROMPT + answer)

    def test_numbers_and_text_tokens_are_the_same_input(self):
        # the simulator accepts input as numbers or as text tokens (what a user types)
        self.assertEqual(solve(1, -3, 2).text, solve("1", "-3", "2").text)

    def test_every_run_ends_with_hlt_and_an_empty_stack(self):
        for inputs, _ in self.CASES:
            with self.subTest(inputs=inputs):
                sim = solve(*inputs)
                self.assertTrue(sim.halted)
                self.assertEqual(sim.sp, 0xFFFF)


class QuadraticInvalidInput(unittest.TestCase):
    def test_values_outside_the_allowed_range_are_rejected(self):
        bad = [(11, 1, 1), (-11, 1, 1), (1, 11, 1), (1, -11, 1), (1, 1, 11), (1, 1, -11),
               (300, 0, 0), (-32768, 1, 1), (32767, 1, 1)]
        for inputs in bad:
            with self.subTest(inputs=inputs):
                self.assertEqual(solve(*inputs).text, TITLE + PROMPT + BAD)

    def test_a_equal_to_zero_is_rejected(self):
        for b, c in [(1, 1), (0, 0), (-10, 10)]:
            with self.subTest(b=b, c=c):
                self.assertEqual(solve(0, b, c).text, TITLE + PROMPT + BAD)

    def test_limits_themselves_are_accepted(self):
        for inputs in [(10, 10, 10), (-10, -10, -10), (10, -10, 10), (-10, 10, -10), (1, 10, -10)]:
            with self.subTest(inputs=inputs):
                self.assertNotIn("Bad input", solve(*inputs).text)

    def test_missing_input_is_a_runtime_error(self):
        with self.assertRaises(SimError) as cm:
            solve(1, 2)
        self.assertEqual(cm.exception.code, "E_INPUT_EMPTY")

    def test_non_numbers_are_a_runtime_error(self):
        with self.assertRaises(SimError) as cm:
            solve("one", 2, 3)
        self.assertEqual(cm.exception.code, "E_INPUT_BAD")

    def test_hex_and_binary_input_are_understood(self):
        self.assertEqual(solve("0x1", "-3", "0b10").text, solve(1, -3, 2).text)


class QuadraticAllInputs(unittest.TestCase):
    """Every valid combination: 20 values of a (not 0) x 21 of b x 21 of c = 8,820 runs."""

    def test_every_valid_input_matches_the_reference_and_true_roots(self):
        worst, steps_max, count = 0.0, 0, 0
        for a in [v for v in range(-10, 11) if v]:
            for b in range(-10, 11):
                for c in range(-10, 11):
                    sim = solve(a, b, c)
                    count += 1
                    steps_max = max(steps_max, sim.steps)
                    self.assertEqual(sim.text, TITLE + PROMPT + reference(a, b, c), (a, b, c))
                    self.assertEqual(sim.sp, 0xFFFF, (a, b, c))
                    d = b * b - 4 * a * c
                    if d < 0:
                        continue
                    shown = sorted(float(x) for x in re.findall(r"x\d? = (-?\d+\.\d)", sim.text))
                    true = sorted({(-b + math.sqrt(d)) / (2 * a), (-b - math.sqrt(d)) / (2 * a)})
                    self.assertEqual(len(shown), len(true), (a, b, c))
                    for s, t in zip(shown, true):
                        worst = max(worst, abs(s - t))
        self.assertEqual(count, 8820)
        self.assertLess(worst, 0.1)               # one decimal place: error stays under 0.1
        self.assertLess(steps_max, 5000)          # no run needs more than a few thousand instructions


class InteractivePrompt(unittest.TestCase):
    """n16sim must show the prompt BEFORE it waits for the user to type."""

    def test_prompt_is_on_screen_before_the_first_read(self):
        shown_at_read = []
        out = io.TextIOWrapper(io.BytesIO(), encoding="ascii", write_through=True)

        class In:
            lines = ["1 -3 2\n"]

            def readline(self):
                shown_at_read.append(out.buffer.getvalue().decode("ascii"))
                return self.lines.pop(0) if self.lines else ""

        with tempfile.TemporaryDirectory() as tmp:
            hexfile = Path(tmp) / "quad.hex"
            hexfile.write_text(to_hex(WORDS))
            with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stdin", In()):
                code = n16sim.main([str(hexfile)])
        self.assertEqual(code, 0)
        self.assertEqual(shown_at_read[0], TITLE + PROMPT)        # visible before the first read
        self.assertEqual(out.buffer.getvalue().decode("ascii"),
                         TITLE + PROMPT + "D = 1\nx1 = 2.0\nx2 = 1.0\n")


class QuadraticCommandLine(unittest.TestCase):
    def run_cli(self, stdin):
        with tempfile.TemporaryDirectory() as tmp:
            hexfile = Path(tmp) / "quad.hex"
            asm = subprocess.run([sys.executable, str(ROOT / "n16asm.py"), str(ROOT / "examples/quad.n16"),
                                  "-o", str(hexfile)], capture_output=True, text=True, cwd=str(ROOT))
            self.assertEqual(asm.returncode, 0, asm.stderr)
            return subprocess.run([sys.executable, str(ROOT / "n16sim.py"), str(hexfile)],
                                  input=stdin, capture_output=True, text=True, cwd=str(ROOT))

    def test_piped_input_on_one_line_or_several(self):
        want = TITLE + PROMPT + "D = 1\nx1 = 2.0\nx2 = 1.0\n"
        for stdin in ("1 -3 2\n", "1\n-3\n2\n", "  1   -3\n\n2\n"):
            with self.subTest(stdin=stdin):
                r = self.run_cli(stdin)
                self.assertEqual((r.returncode, r.stdout), (0, want))

    def test_missing_input_gives_a_runtime_error_and_exit_code_1(self):
        r = self.run_cli("1 2\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("E_INPUT_EMPTY", r.stderr)
        self.assertTrue(r.stdout.startswith(TITLE + PROMPT))      # the prompt was still shown


if __name__ == "__main__":
    unittest.main()
