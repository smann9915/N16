#!/usr/bin/env python3
"""Proof-of-concept demo: assemble and run the examples, then show errors and a trace.
Usage: python demo.py"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def sh(work, script, *args, stdin=""):
    print("$ python %s %s%s" % (script, " ".join(args),
                                ("   # stdin: %s" % stdin) if stdin else ""))
    r = subprocess.run([sys.executable, os.path.join(HERE, script)] + list(args),
                       input=stdin, text=True, capture_output=True, cwd=work)
    for line in (r.stdout + r.stderr).splitlines():
        print("  " + line)
    print("  [exit %d]\n" % r.returncode)
    return r


with tempfile.TemporaryDirectory() as work:
    for name in ("sum", "max", "mul", "pong", "quad"):
        shutil.copy(os.path.join(HERE, "examples", name + ".n16"), work)

    print("== 1. Assemble and run the three Module 1 examples ==\n")
    sh(work, "n16asm.py", "sum.n16", "-l", "sum.lst")
    sh(work, "n16sim.py", "sum.hex")
    print("  sum.lst:")
    for line in open(os.path.join(work, "sum.lst")).read().splitlines():
        print("    " + line)
    print()
    sh(work, "n16asm.py", "max.n16")
    sh(work, "n16sim.py", "max.hex", stdin="7 12")
    sh(work, "n16sim.py", "max.hex", stdin="-5 -8")
    sh(work, "n16asm.py", "mul.n16")
    sh(work, "n16sim.py", "mul.hex")

    print("== 2. Instruction trace of sum.n16 (first 6 steps) ==\n")
    r = subprocess.run([sys.executable, os.path.join(HERE, "n16sim.py"), "sum.hex", "--trace"],
                       capture_output=True, text=True, cwd=work)
    print("$ python n16sim.py sum.hex --trace")
    print("\n".join("  " + l for l in r.stderr.splitlines()[:6]) + "\n")

    print("== 3. Invalid program: assembler errors ==\n")
    with open(os.path.join(work, "bad.n16"), "w") as f:
        f.write("LDI R1, 300\nADD R1, R2\nBNE nowhere\nMUL R1,R2,R3\n")
    sh(work, "n16asm.py", "bad.n16")

    print("== 4. Runtime error: second IN has no input ==\n")
    sh(work, "n16sim.py", "max.hex", stdin="5")

    print("== 5. Pong: assemble, then run 60 frames and print the display as text ==\n")
    print("   (python n16display.py pong.hex opens the real window with keyboard input)\n")
    sh(work, "n16asm.py", "pong.n16")
    sh(work, "n16display.py", "pong.hex", "--snapshot", "60")

    print("== 6. Quadratic solver: the user types a, b, c and the program solves a*x^2 + b*x + c = 0 ==\n")
    sh(work, "n16asm.py", "quad.n16")
    sh(work, "n16sim.py", "quad.hex", stdin="1 -3 2")     # two roots
    sh(work, "n16sim.py", "quad.hex", stdin="1 0 -2")     # irrational roots
    sh(work, "n16sim.py", "quad.hex", stdin="1 2 5")      # no real roots
    sh(work, "n16sim.py", "quad.hex", stdin="0 1 1")      # invalid: a must not be 0
