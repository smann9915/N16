"""N16 simulator: fetch, decode, execute until HLT or a runtime error."""

import re

from .isa import (MASK, MEM_WORDS, IO_KEYS, IO_FRAME, decode, disassemble,
                  to_signed16, parse_int)

HEX_RE = re.compile(r"^[0-9A-Fa-f]{4}$")


class SimError(Exception):
    def __init__(self, code, pc, msg):
        super().__init__(msg)
        self.code = code
        self.pc = pc
        self.msg = msg

    def __str__(self):
        return "runtime error: %s at PC=0x%04X: %s" % (self.code, self.pc, self.msg)


def load_hex(text):
    """Parse a .hex file (one 4-digit word per line; blank lines and ;/# comments ignored)."""
    words = []
    for n, raw in enumerate(text.splitlines(), 1):
        s = raw.split(";")[0].split("#")[0].strip()
        if not s:
            continue
        if not HEX_RE.match(s):
            raise ValueError("line %d: expected a 4-digit hex word, got '%s'" % (n, s))
        words.append(int(s, 16))
    if len(words) > MEM_WORDS:
        raise ValueError("program exceeds memory (%d words)" % len(words))
    return words


class Sim:
    def __init__(self, words, inputs=(), max_steps=1_000_000, trace=None):
        if len(words) > MEM_WORDS:
            raise ValueError("program exceeds memory")
        self.mem = [0] * MEM_WORDS
        for i, w in enumerate(words):
            self.mem[i] = w & MASK
        self.regs = [0] * 8
        self.regs[7] = 0xFFFF            # SP
        self.pc = 0
        self.z = self.n = self.c = self.v = 0
        self.halted = False
        self.steps = 0
        self.out = bytearray()
        self.keys = 0                    # key bitmask read through IO_KEYS (set by the front end)
        self.frame = 0                   # number of frames presented (stores to IO_FRAME)
        self.frame_ready = False
        self.max_steps = max_steps
        self.trace = trace               # optional callable(str)
        self._inputs = iter(inputs)

    # ---- helpers
    @property
    def text(self):
        return self.out.decode("latin-1")

    @property
    def sp(self):
        return self.regs[7]

    def _nz(self, res):
        self.z = 1 if res == 0 else 0
        self.n = (res >> 15) & 1

    def _add(self, a, b):
        r = a + b
        res = r & MASK
        self.c = (r >> 16) & 1
        self.v = 1 if (~(a ^ b) & (a ^ res) & 0x8000) else 0
        return res

    def _sub(self, a, b):
        r = a + ((~b) & MASK) + 1        # C=1 means "no borrow" (ARM convention)
        res = r & MASK
        self.c = (r >> 16) & 1
        self.v = 1 if ((a ^ b) & (a ^ res) & 0x8000) else 0
        return res

    def _taken(self, cond):
        if cond == "BR":
            return True
        if cond == "BEQ":
            return self.z == 1
        if cond == "BNE":
            return self.z == 0
        if cond == "BLT":
            return self.n != self.v
        if cond == "BGE":
            return self.n == self.v
        if cond == "BHS":
            return self.c == 1
        return self.c == 0               # BLO

    def _push(self, val):
        self.regs[7] = (self.regs[7] - 1) & MASK
        self.mem[self.regs[7]] = val & MASK

    def _pop(self):
        val = self.mem[self.regs[7]]
        self.regs[7] = (self.regs[7] + 1) & MASK
        return val

    def _next_input(self, pc):
        try:
            tok = next(self._inputs)
        except StopIteration:
            raise SimError("E_INPUT_EMPTY", pc, "IN executed with empty input")
        if isinstance(tok, int):
            return tok & MASK
        try:
            return parse_int(tok) & MASK
        except ValueError:
            raise SimError("E_INPUT_BAD", pc, "invalid input token '%s'" % tok)

    # ---- execution
    def step(self):
        pc = self.pc
        w = self.mem[pc]
        ins = decode(w)
        if ins is None:
            raise SimError("E_ILLEGAL", pc, "illegal instruction 0x%04X" % w)
        self.steps += 1
        r = self.regs
        nxt = pc + 1
        kind = ins[0]

        if kind == "R3":
            _, name, rd, rs, rt = ins
            a, b = r[rs], r[rt]
            if name == "ADD":
                res = self._add(a, b)
            elif name == "SUB":
                res = self._sub(a, b)
            elif name in ("AND", "OR", "XOR"):
                res = {"AND": a & b, "OR": a | b, "XOR": a ^ b}[name]
                self.c = self.v = 0
            else:                        # SHL / SHR: count is rt & 15
                cnt = b & 15
                if name == "SHL":
                    res = (a << cnt) & MASK
                    self.c = (a >> (16 - cnt)) & 1 if cnt else 0
                else:
                    res = a >> cnt
                    self.c = (a >> (cnt - 1)) & 1 if cnt else 0
                self.v = 0
            self._nz(res)
            r[rd] = res
        elif kind == "NOT":
            res = ~r[ins[2]] & MASK
            self.c = self.v = 0
            self._nz(res)
            r[ins[1]] = res
        elif kind == "ADDI":
            _, rd, rs, imm = ins
            res = self._add(r[rs], imm & MASK)
            self._nz(res)
            r[rd] = res
        elif kind == "LDI":
            r[ins[1]] = ins[2] & MASK
        elif kind == "LD":
            _, rd, rs, imm = ins
            addr = (r[rs] + imm) & MASK
            if addr == IO_KEYS:
                r[rd] = self.keys & MASK
            elif addr == IO_FRAME:
                r[rd] = self.frame & MASK
            else:
                r[rd] = self.mem[addr]
        elif kind == "ST":
            _, rd, rs, imm = ins
            addr = (r[rs] + imm) & MASK
            self.mem[addr] = r[rd]
            if addr == IO_FRAME:         # "present frame": the front end redraws and paces
                self.frame += 1
                self.frame_ready = True
        elif kind == "B":
            if self._taken(ins[1]):
                nxt = pc + 1 + ins[2]
        elif kind == "CMP":
            self._nz(self._sub(r[ins[1]], r[ins[2]]))
        elif kind == "CALL":
            self._push(nxt)
            nxt = ins[1]
        else:                            # Z-format
            _, name, rd = ins
            if name == "RET":
                nxt = self._pop()
            elif name == "PUSH":
                self._push(r[rd])        # value of rd is read before SP changes
            elif name == "POP":
                r[rd] = self._pop()      # rd is written last, so POP SP loads SP
            elif name == "IN":
                r[rd] = self._next_input(pc)
            elif name == "OUT":
                self.out += ("%d\n" % to_signed16(r[rd])).encode("ascii")
            elif name == "OUTC":
                self.out.append(r[rd] & 0xFF)
            elif name == "HLT":
                self.halted = True
            # NOP: nothing

        if self.trace:
            self.trace("%04X: %04X  %-22s %s  Z%dN%dC%dV%d" % (
                pc, w, disassemble(w, pc),
                " ".join("R%d=%04X" % (i, v) for i, v in enumerate(r)),
                self.z, self.n, self.c, self.v))
        if self.halted:
            return                       # PC stays on the HLT
        if not 0 <= nxt <= MASK:
            raise SimError("E_PC_RANGE", pc, "PC out of range")
        self.pc = nxt

    def run_frame(self, budget=100_000):
        """Run until the program presents a frame, halts, or `budget` steps pass.

        Used by the display front end. Returns True if a frame was presented.
        The global max_steps limit does not apply here: games run until closed.
        """
        self.frame_ready = False
        n = 0
        while not self.halted and not self.frame_ready and n < budget:
            self.step()
            n += 1
        return self.frame_ready

    def run(self):
        while not self.halted:
            if self.steps >= self.max_steps:
                raise SimError("E_STEP_LIMIT", self.pc,
                               "step limit exceeded (possible infinite loop)")
            self.step()
        return self
