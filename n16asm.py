#!/usr/bin/env python3
"""n16asm: assemble an N16 source file into a .hex file (one 4-digit hex word per line)."""
import argparse
import os
import sys

from n16 import assemble, to_hex


def main(argv=None):
    ap = argparse.ArgumentParser(prog="n16asm", description="N16 assembler")
    ap.add_argument("source", help="input .n16 file")
    ap.add_argument("-o", "--output", help="output .hex file (default: source with .hex extension)")
    ap.add_argument("-l", "--listing", help="also write a listing file")
    args = ap.parse_args(argv)

    try:
        with open(args.source, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        print("n16asm: cannot read %s: %s" % (args.source, e.strerror), file=sys.stderr)
        return 2

    res = assemble(text, args.source)
    if not res.ok:
        for d in res.errors:
            print(d.format(args.source), file=sys.stderr)
        print("%d error(s); no output written" % len(res.errors), file=sys.stderr)
        return 1

    out = args.output or os.path.splitext(args.source)[0] + ".hex"
    with open(out, "w", encoding="ascii") as f:
        f.write(to_hex(res.words))
    if args.listing:
        with open(args.listing, "w", encoding="utf-8") as f:
            f.write("\n".join(res.listing) + "\n")
    print("%s: %d words -> %s" % (args.source, len(res.words), out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
