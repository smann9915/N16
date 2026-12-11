#!/usr/bin/env python3
"""n16sim: run an assembled N16 .hex program.

Input for IN comes from --input, or from stdin (read lazily, line by line).
Exit codes: 0 = HLT reached, 1 = runtime error, 2 = bad usage or bad file.
"""
import argparse
import sys

from n16 import Sim, SimError, load_hex


def stdin_tokens():
    for line in sys.stdin:
        for tok in line.split():
            yield tok


def main(argv=None):
    ap = argparse.ArgumentParser(prog="n16sim", description="N16 simulator")
    ap.add_argument("program", help=".hex file produced by n16asm")
    ap.add_argument("--input", help="whitespace-separated integers for IN (default: read stdin)")
    ap.add_argument("--max-steps", type=int, default=1_000_000, help="step limit (default 1000000)")
    ap.add_argument("--trace", action="store_true", help="print each executed instruction to stderr")
    ap.add_argument("--dump", action="store_true", help="print registers and flags to stderr at exit")
    args = ap.parse_args(argv)

    try:
        with open(args.program, encoding="ascii") as f:
            words = load_hex(f.read())
    except (OSError, ValueError, UnicodeDecodeError) as e:
        msg = e.strerror if isinstance(e, OSError) else e
        print("n16sim: cannot load %s: %s" % (args.program, msg), file=sys.stderr)
        return 2

    tokens = args.input.split() if args.input is not None else stdin_tokens()
    trace = (lambda s: print(s, file=sys.stderr)) if args.trace else None
    sim = Sim(words, tokens, max_steps=args.max_steps, trace=trace)

    code = 0
    try:
        sim.run()
    except SimError as e:
        code = 1
        err = e
    sys.stdout.flush()
    sys.stdout.buffer.write(bytes(sim.out))
    sys.stdout.buffer.flush()
    if code:
        print(err, file=sys.stderr)
    if args.dump:
        print("PC=%04X steps=%d %s Z%dN%dC%dV%d" % (
            sim.pc, sim.steps, " ".join("R%d=%04X" % (i, v) for i, v in enumerate(sim.regs)),
            sim.z, sim.n, sim.c, sim.v), file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
