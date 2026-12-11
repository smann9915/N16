"""N16 instruction-set definitions, instruction decoder and disassembler.

This module is the single source of truth for encodings. The assembler
builds words from these tables and the simulator decodes them with
``decode``, so the two cannot drift apart.
"""

from functools import lru_cache

MASK = 0xFFFF
MEM_WORDS = 1 << 16

# ---- Memory-mapped I/O (no extra instructions: ordinary LD/ST reach these addresses)
DISPLAY_W = 48
DISPLAY_H = 48
DISPLAY_BASE = 0xF000                      # pixel (x, y) is the word at BASE + y*48 + x
DISPLAY_WORDS = DISPLAY_W * DISPLAY_H      # 2304 words (0xF000-0xF8FF); colour = word & 0xF
IO_KEYS = 0xEFFF                           # read: bitmask of keys currently held
IO_FRAME = 0xEFFE                          # write: present the frame; read: frames presented
KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT, KEY_ACTION = 1, 2, 4, 8, 16

# Opcode 0x0 is the register-register group; the low 3 bits select the operation.
R_FUNCS = {"ADD": 0, "SUB": 1, "AND": 2, "OR": 3, "XOR": 4, "SHL": 5, "SHR": 6, "NOT": 7}
FUNC_NAMES = {v: k for k, v in R_FUNCS.items()}

# Branch conditions live in bits 11-9 of opcode 0x5. Condition 7 is reserved.
CONDS = {"BR": 0, "BEQ": 1, "BNE": 2, "BLT": 3, "BGE": 4, "BHS": 5, "BLO": 6}
COND_NAMES = {v: k for k, v in CONDS.items()}

OP_R, OP_ADDI, OP_LDI, OP_LD, OP_ST, OP_B, OP_CMP, OP_CALL = range(8)

# Opcodes 0x8-0xF: one register (bits 11-9) or nothing; every other bit must be 0.
Z_OPS = {"RET": 0x8, "PUSH": 0x9, "POP": 0xA, "IN": 0xB,
         "OUT": 0xC, "OUTC": 0xD, "HLT": 0xE, "NOP": 0xF}
Z_NAMES = {v: k for k, v in Z_OPS.items()}
Z_WITH_REG = {"PUSH", "POP", "IN", "OUT", "OUTC"}


def sext(value, bits):
    """Sign-extend the low ``bits`` bits of ``value``."""
    sign = 1 << (bits - 1)
    value &= (1 << bits) - 1
    return (value ^ sign) - sign


def to_signed16(value):
    return sext(value, 16)


def parse_int(text):
    """Parse decimal, 0x hex or 0b binary with an optional sign."""
    t = text.strip().lower()
    sign = 1
    if t[:1] in ("+", "-"):
        sign = -1 if t[0] == "-" else 1
        t = t[1:]
    if t.startswith("0x"):
        return sign * int(t[2:], 16)
    if t.startswith("0b"):
        return sign * int(t[2:], 2)
    return sign * int(t, 10)


@lru_cache(maxsize=None)
def decode(word):
    """Decode a 16-bit word.

    Returns a tuple whose first element names the instruction kind, or
    ``None`` if the word is not a legal N16 instruction (reserved
    condition, or a field that must be zero is not).
    """
    op = (word >> 12) & 0xF
    rd = (word >> 9) & 7
    rs = (word >> 6) & 7
    rt = (word >> 3) & 7
    func = word & 7
    if op == OP_R:
        if func == 7:  # NOT: the rt field must be 000
            return ("NOT", rd, rs) if rt == 0 else None
        return ("R3", FUNC_NAMES[func], rd, rs, rt)
    if op == OP_ADDI:
        return ("ADDI", rd, rs, sext(word, 6))
    if op == OP_LDI:
        return ("LDI", rd, sext(word, 9))
    if op == OP_LD:
        return ("LD", rd, rs, sext(word, 6))
    if op == OP_ST:
        return ("ST", rd, rs, sext(word, 6))
    if op == OP_B:
        return ("B", COND_NAMES[rd], sext(word, 9)) if rd in COND_NAMES else None
    if op == OP_CMP:
        return ("CMP", rs, rt) if rd == 0 and func == 0 else None
    if op == OP_CALL:
        return ("CALL", word & 0xFFF)
    name = Z_NAMES[op]
    if name in Z_WITH_REG:
        return ("Z", name, rd) if (word & 0x1FF) == 0 else None
    return ("Z", name, None) if (word & 0xFFF) == 0 else None


def _addr_text(target):
    return "0x%04X" % target if target >= 0 else str(target)


def disassemble(word, pc=0):
    """Return assembler text for ``word`` located at address ``pc``.

    Branch targets are printed as absolute addresses, which the assembler
    accepts. Illegal words come back as a ``.word`` directive, so
    assembling the output always reproduces the input word.
    """
    ins = decode(word)
    if ins is None:
        return ".word 0x%04X" % word
    kind = ins[0]
    if kind == "R3":
        _, name, rd, rs, rt = ins
        return "%s R%d, R%d, R%d" % (name, rd, rs, rt)
    if kind == "NOT":
        return "NOT R%d, R%d" % (ins[1], ins[2])
    if kind == "ADDI":
        return "ADDI R%d, R%d, %d" % ins[1:]
    if kind == "LDI":
        return "LDI R%d, %d" % ins[1:]
    if kind in ("LD", "ST"):
        _, rd, rs, imm = ins
        return "%s R%d, [R%d%+d]" % (kind, rd, rs, imm)
    if kind == "B":
        return "%s %s" % (ins[1], _addr_text(pc + 1 + ins[2]))
    if kind == "CMP":
        return "CMP R%d, R%d" % (ins[1], ins[2])
    if kind == "CALL":
        return "CALL %s" % _addr_text(ins[1])
    _, name, reg = ins
    return name if reg is None else "%s R%d" % (name, reg)
