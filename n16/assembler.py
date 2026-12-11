"""N16 two-pass assembler.

Pass 1 parses every line, records labels/constants and assigns addresses.
Pass 2 encodes instructions, resolving labels. All errors in the file are
collected, so one run reports every problem it can find.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List

from .isa import (MASK, MEM_WORDS, R_FUNCS, CONDS, Z_OPS, Z_WITH_REG,
                  OP_ADDI, OP_LDI, OP_LD, OP_ST, OP_B, OP_CMP, OP_CALL, parse_int)

REGS = {"R%d" % i: i for i in range(8)}
REGS["SP"] = 7

IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
LABEL_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:(.*)$")
STATEMENT_RE = re.compile(r"^(\.?[A-Za-z_][A-Za-z0-9_]*)\s*(.*)$")
NUM_RE = re.compile(r"^[+-]?(0[xX][0-9a-fA-F]+|0[bB][01]+|[0-9]+)$")
CHAR_RE = re.compile(r"^'(\\.|[^\\'])'$")
MEM_RE = re.compile(r"^\[([^+\-\]]+)(?:([+-])([^\]]+))?\]$")
ESCAPES = {"n": 10, "t": 9, "r": 13, "0": 0, "\\": 92, "'": 39}

# Number of operands each mnemonic takes.
ARITY = {m: 3 for m in R_FUNCS}
ARITY["NOT"] = 2
ARITY.update({"MOV": 2, "ADDI": 3, "LDI": 2, "LD": 2, "ST": 2, "CMP": 2, "CALL": 1})
ARITY.update({m: 1 for m in CONDS})
ARITY.update({m: (1 if m in Z_WITH_REG else 0) for m in Z_OPS})


class AsmFail(Exception):
    """Internal: one problem found in one statement."""

    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code
        self.msg = msg


@dataclass
class Diagnostic:
    line: int
    code: str
    message: str

    def format(self, filename="<input>"):
        return "%s:%d: error: %s: %s" % (filename, self.line, self.code, self.message)


@dataclass
class AsmResult:
    words: List[int] = field(default_factory=list)
    errors: List[Diagnostic] = field(default_factory=list)
    listing: List[str] = field(default_factory=list)
    symbols: Dict[str, int] = field(default_factory=dict)

    @property
    def ok(self):
        return not self.errors


@dataclass
class _Stmt:
    line: int
    mn: str
    ops: List[str]
    addr: int
    size: int
    src: str
    bad: bool = False


# ---------------------------------------------------------------- lexing

def strip_comment(line):
    """Remove a ';' comment, ignoring ';' inside a character literal."""
    in_quote = False
    i = 0
    while i < len(line):
        ch = line[i]
        if in_quote:
            if ch == "\\":
                i += 1
            elif ch == "'":
                in_quote = False
        elif ch == "'":
            in_quote = True
        elif ch == ";":
            return line[:i]
        i += 1
    return line


def split_operands(text):
    """Split on commas, ignoring commas inside a character literal."""
    parts, cur, in_quote, i = [], [], False, 0
    while i < len(text):
        ch = text[i]
        if in_quote:
            cur.append(ch)
            if ch == "\\" and i + 1 < len(text):
                cur.append(text[i + 1])
                i += 1
            elif ch == "'":
                in_quote = False
        elif ch == "'":
            in_quote = True
            cur.append(ch)
        elif ch == ",":
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    parts.append("".join(cur).strip())
    return parts


def parse_statement(line):
    """Return (MNEMONIC, operands, mnemonic-as-written) for a non-empty line."""
    m = STATEMENT_RE.match(line)
    if not m:
        raise AsmFail("E_SYNTAX", "cannot parse '%s'" % line)
    written = m.group(1)
    rest = m.group(2).strip()
    ops = split_operands(rest) if rest else []
    for k, op in enumerate(ops):
        if op == "":
            raise AsmFail("E_SYNTAX", "empty operand")
        if op.startswith("["):
            ops[k] = re.sub(r"\s+", "", op)
        elif re.search(r"\s", op) and not CHAR_RE.match(op):
            raise AsmFail("E_SYNTAX", "expected ',' between operands")
    return written.upper(), ops, written


# ------------------------------------------------------------ operands

def reg(tok):
    r = REGS.get(tok.strip().upper())
    if r is None:
        raise AsmFail("E_BAD_REG", "invalid register '%s'" % tok)
    return r


def value(tok, syms):
    t = tok.strip()
    if NUM_RE.match(t):
        return parse_int(t)
    m = CHAR_RE.match(t)
    if m:
        s = m.group(1)
        if len(s) == 2:
            if s[1] not in ESCAPES:
                raise AsmFail("E_SYNTAX", "unknown escape '%s' in character literal" % s)
            return ESCAPES[s[1]]
        return ord(s)
    if IDENT_RE.match(t):
        if t.upper() in REGS:
            raise AsmFail("E_SYNTAX", "expected a value, got register '%s'" % t)
        if t in syms:
            return syms[t]
        raise AsmFail("E_UNDEF_LABEL", "undefined label '%s'" % t)
    raise AsmFail("E_SYNTAX", "invalid operand '%s'" % t)


def check_range(v, lo, hi):
    if not lo <= v <= hi:
        raise AsmFail("E_IMM_RANGE", "immediate %d out of range %d..%d" % (v, lo, hi))
    return v


def parse_mem(tok, syms):
    m = MEM_RE.match(tok)
    if not m:
        raise AsmFail("E_SYNTAX", "expected memory operand like [Rs+imm], got '%s'" % tok)
    base = reg(m.group(1))
    off = 0
    if m.group(2):
        off = value(m.group(3), syms)
        if m.group(2) == "-":
            off = -off
    return base, check_range(off, -32, 31)


def _addr_text(t):
    return "0x%04X" % t if t >= 0 else str(t)


# ------------------------------------------------------------ encoding

def encode(st, syms):
    """Encode one statement into a list of words."""
    mn, ops = st.mn, st.ops
    if mn == ".WORD":
        words = []
        for o in ops:
            v = value(o, syms)
            if not -32768 <= v <= 65535:
                raise AsmFail("E_IMM_RANGE", "word value %d out of range -32768..65535" % v)
            words.append(v & MASK)
        return words
    if mn in R_FUNCS and mn != "NOT":
        rd, rs, rt = reg(ops[0]), reg(ops[1]), reg(ops[2])
        return [(rd << 9) | (rs << 6) | (rt << 3) | R_FUNCS[mn]]
    if mn == "NOT":
        rd, rs = reg(ops[0]), reg(ops[1])
        return [(rd << 9) | (rs << 6) | R_FUNCS["NOT"]]
    if mn in ("ADDI", "MOV"):
        rd, rs = reg(ops[0]), reg(ops[1])
        imm = 0 if mn == "MOV" else check_range(value(ops[2], syms), -32, 31)
        return [(OP_ADDI << 12) | (rd << 9) | (rs << 6) | (imm & 0x3F)]
    if mn == "LDI":
        rd = reg(ops[0])
        imm = check_range(value(ops[1], syms), -256, 255)
        return [(OP_LDI << 12) | (rd << 9) | (imm & 0x1FF)]
    if mn in ("LD", "ST"):
        rd = reg(ops[0])
        base, off = parse_mem(ops[1], syms)
        op = OP_LD if mn == "LD" else OP_ST
        return [(op << 12) | (rd << 9) | (base << 6) | (off & 0x3F)]
    if mn in CONDS:
        off = value(ops[0], syms) - (st.addr + 1)
        if not -256 <= off <= 255:
            raise AsmFail("E_BRANCH_RANGE", "branch target out of range (offset %d)" % off)
        return [(OP_B << 12) | (CONDS[mn] << 9) | (off & 0x1FF)]
    if mn == "CMP":
        rs, rt = reg(ops[0]), reg(ops[1])
        return [(OP_CMP << 12) | (rs << 6) | (rt << 3)]
    if mn == "CALL":
        target = value(ops[0], syms)
        if not 0 <= target <= 0xFFF:
            raise AsmFail("E_CALL_RANGE",
                          "call target %s exceeds 12-bit address" % _addr_text(target))
        return [(OP_CALL << 12) | target]
    op = Z_OPS[mn]
    if mn in Z_WITH_REG:
        return [(op << 12) | (reg(ops[0]) << 9)]
    return [op << 12]


def _plural(n):
    return "%d operand%s" % (n, "" if n == 1 else "s")


# ------------------------------------------------------------ assembler

def assemble(text, filename="<input>"):
    errors = []
    syms = {}
    sym_line = {}
    stmts = []
    addr = 0
    overflow_reported = False

    def err(line, code, msg):
        errors.append(Diagnostic(line, code, msg))

    def define(name, val, line):
        if name.upper() in REGS:
            raise AsmFail("E_SYNTAX", "'%s' is a register name and cannot be a label" % name)
        if name in syms:
            raise AsmFail("E_DUP_LABEL", "duplicate label '%s' (first defined at line %d)"
                          % (name, sym_line[name]))
        syms[name] = val
        sym_line[name] = line

    # ---- pass 1: labels, constants, addresses
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = strip_comment(raw).strip()
        m = LABEL_RE.match(line)
        if m:
            try:
                define(m.group(1), addr, lineno)
            except AsmFail as e:
                err(lineno, e.code, e.msg)
            line = m.group(2).strip()
        if not line:
            continue
        try:
            mn, ops, written = parse_statement(line)
            if mn == ".EQU":
                if len(ops) != 2:
                    raise AsmFail("E_OPERAND_COUNT",
                                  ".equ expects 2 operands, got %d" % len(ops))
                if not IDENT_RE.match(ops[0]):
                    raise AsmFail("E_SYNTAX", "expected a name, got '%s'" % ops[0])
                define(ops[0], value(ops[1], syms), lineno)
                continue
            if mn == ".WORD":
                if not ops:
                    raise AsmFail("E_OPERAND_COUNT", ".word expects at least 1 value, got 0")
                size = len(ops)
            elif mn.startswith("."):
                raise AsmFail("E_UNKNOWN_OP", "unknown directive '%s'" % written)
            elif mn not in ARITY:
                raise AsmFail("E_UNKNOWN_OP", "unknown mnemonic '%s'" % written)
            else:
                if len(ops) != ARITY[mn]:
                    raise AsmFail("E_OPERAND_COUNT", "%s expects %s, got %d"
                                  % (mn, _plural(ARITY[mn]), len(ops)))
                size = 1
            bad = False
        except AsmFail as e:
            err(lineno, e.code, e.msg)
            mn, ops, size, bad = "?", [], 1, True
        if addr + size > MEM_WORDS and not overflow_reported:
            err(lineno, "E_PROGRAM_SIZE", "program exceeds memory")
            overflow_reported = True
        stmts.append(_Stmt(lineno, mn, ops, addr, size, raw.rstrip(), bad))
        addr += size

    # ---- pass 2: encode
    words, listing = [], []
    for st in stmts:
        if st.bad:
            ws = [0] * st.size
        else:
            try:
                ws = encode(st, syms)
            except AsmFail as e:
                err(st.line, e.code, e.msg)
                ws = [0] * st.size
        for i, w in enumerate(ws):
            src = st.src.strip() if i == 0 else ""
            listing.append("%04X  %04X  %4d  %s" % ((st.addr + i) & 0xFFFFF, w, st.line, src))
        words.extend(ws)

    errors.sort(key=lambda d: d.line)
    return AsmResult(words, errors, listing, dict(syms))


def to_hex(words):
    """Text .hex format: one 4-digit hex word per line."""
    return "".join("%04X\n" % w for w in words)
