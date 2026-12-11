"""N16 automated tests. Run from the project root:  python -m unittest discover -v"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from n16 import assemble, to_hex, Sim, SimError, load_hex, decode, disassemble  # noqa: E402

EX = ROOT / "examples"


def asm(src):
    res = assemble(src)
    assert res.ok, [d.format() for d in res.errors]
    return res.words


def run(src, inputs=(), **kw):
    sim = Sim(asm(src), inputs, **kw)
    sim.run()
    return sim


def errs(src):
    return [(d.line, d.code, d.message) for d in assemble(src).errors]


def sx(v):
    return v - 0x10000 if v & 0x8000 else v


# ------------------------------------------------------------------ encoding
class EncodingTests(unittest.TestCase):
    def check(self, table):
        for text, word in table.items():
            with self.subTest(text):
                self.assertEqual(asm(text), [word])

    def test_register_group(self):
        self.check({
            "ADD R1,R2,R3": 0x0298, "SUB R1,R2,R3": 0x0299, "AND R1,R2,R3": 0x029A,
            "OR R1,R2,R3": 0x029B, "XOR R1,R2,R3": 0x029C, "SHL R1,R2,R3": 0x029D,
            "SHR R1,R2,R3": 0x029E, "NOT R1,R2": 0x0287,
        })

    def test_immediate_and_memory_forms(self):
        self.check({
            "LDI R2,-1": 0x25FF, "ADDI R1,R1,-1": 0x127F, "LD R1,[R2+3]": 0x3283,
            "ST R1,[R2+3]": 0x4283, "LD R1,[R2]": 0x3280, "LD R1,[R2-1]": 0x32BF,
            "LD R1, [ R2 + 3 ]": 0x3283,
        })

    def test_no_operand_and_single_register_forms(self):
        self.check({
            "CMP R1,R2": 0x6050, "CALL 0x010": 0x7010, "RET": 0x8000, "PUSH R3": 0x9600,
            "POP R2": 0xA400, "IN R1": 0xB200, "OUT R1": 0xC200, "OUTC R1": 0xD200,
            "HLT": 0xE000, "NOP": 0xF000,
        })

    def test_immediate_boundaries_accepted(self):
        self.check({"LDI R1,255": 0x22FF, "LDI R1,-256": 0x2300,
                    "ADDI R1,R1,31": 0x125F, "ADDI R1,R1,-32": 0x1260})

    def test_branch_conditions(self):
        self.check({"l: BR l": 0x51FF, "l: BEQ l": 0x53FF, "l: BNE l": 0x55FF,
                    "l: BLT l": 0x57FF, "l: BGE l": 0x59FF, "l: BHS l": 0x5BFF,
                    "l: BLO l": 0x5DFF})
        self.assertEqual(asm("BR n\nn: HLT"), [0x5000, 0xE000])       # forward, offset 0

    def test_case_insensitive_mnemonics_registers_and_sp_alias(self):
        self.check({"add r1, r2, r3": 0x0298, "push sp": 0x9E00, "ADD sp,R0,R0": 0x0E00})

    def test_labels_are_case_sensitive(self):
        self.assertEqual(errs("Loop: NOP\nBR loop"), [(2, "E_UNDEF_LABEL", "undefined label 'loop'")])

    def test_number_formats_and_char_literals(self):
        self.check({"LDI R1,0x1F": 0x221F, "LDI R1,0b101": 0x2205, "LDI R1,'A'": 0x2241,
                    "LDI R1,010": 0x220A, "LDI R1,';'": 0x223B, "LDI R1,'\\n'": 0x220A})

    def test_directives(self):
        self.assertEqual(asm(".word 0x1234, -1, 65535"), [0x1234, 0xFFFF, 0xFFFF])
        self.assertEqual(asm(".equ N, 10\nLDI R1, N"), [0x220A])
        self.assertEqual(asm(".equ A, 3\n.equ B, A\nLDI R1, B"), [0x2203])

    def test_label_alone_on_line_binds_to_next_address(self):
        words = asm("NOP\nhere:\n\n  ; comment\nNOP\nBR here")
        self.assertEqual(words[2], 0x51FE)  # target 1, branch at 2 -> offset -2

    def test_mov_is_addi_zero(self):
        self.assertEqual(asm("mov r1, r2"), asm("ADDI R1,R2,0"))

    def test_comments_and_blank_lines(self):
        self.assertEqual(asm("\n; only a comment\n   HLT ; trailing\n"), [0xE000])

    def test_label_used_as_ldi_value(self):
        self.assertEqual(asm("NOP\nx: NOP\nLDI R1, x"), [0xF000, 0xF000, 0x2201])

    def test_branch_offset_limits(self):
        fwd_ok = asm("BR far\n" + "NOP\n" * 255 + "far: HLT")
        self.assertEqual(fwd_ok[0], 0x50FF)                       # +255
        back_ok = asm("top: NOP\n" + "NOP\n" * 254 + "BR top")
        self.assertEqual(back_ok[-1], 0x5100)                     # -256

    def test_examples_match_documented_machine_code(self):
        expected = {
            "sum": "2200 240A 0250 14BF 55FD C200 E000",
            "max": "B200 B400 6050 5802 C400 E000 C200 E000",
            "mul": "2205 2404 2600 06C8 14BF 55FD C600 E000",
        }
        for name, hexes in expected.items():
            with self.subTest(name):
                words = asm((EX / (name + ".n16")).read_text())
                self.assertEqual(" ".join("%04X" % w for w in words), hexes)


# --------------------------------------------------------- assembler errors
class AssemblerErrorTests(unittest.TestCase):
    def one(self, src, code, msg=None, line=1):
        e = errs(src)
        self.assertTrue(e, "expected an error for %r" % src)
        self.assertEqual((e[0][0], e[0][1]), (line, code))
        if msg:
            self.assertEqual(e[0][2], msg)

    def test_unknown_mnemonic(self):
        self.one("MUL R1,R2,R3", "E_UNKNOWN_OP", "unknown mnemonic 'MUL'")
        self.one(".foo 1", "E_UNKNOWN_OP")

    def test_operand_count(self):
        self.one("ADD R1,R2", "E_OPERAND_COUNT", "ADD expects 3 operands, got 2")
        self.one("HLT R1", "E_OPERAND_COUNT", "HLT expects 0 operands, got 1")
        self.one("OUT", "E_OPERAND_COUNT", "OUT expects 1 operand, got 0")

    def test_bad_register(self):
        self.one("LDI R8, 1", "E_BAD_REG", "invalid register 'R8'")
        self.one("ADD R1,R2,5", "E_BAD_REG")

    def test_immediate_range(self):
        self.one("ADDI R1,R1,40", "E_IMM_RANGE", "immediate 40 out of range -32..31")
        self.one("ADDI R1,R1,32", "E_IMM_RANGE")
        self.one("ADDI R1,R1,-33", "E_IMM_RANGE")
        self.one("LDI R1, 300", "E_IMM_RANGE", "immediate 300 out of range -256..255")
        self.one("LDI R1, 256", "E_IMM_RANGE")
        self.one("LDI R1, -257", "E_IMM_RANGE")
        self.one("LD R1,[R2+32]", "E_IMM_RANGE")
        self.one(".word 70000", "E_IMM_RANGE")

    def test_undefined_label(self):
        self.one("BNE nowhere", "E_UNDEF_LABEL", "undefined label 'nowhere'")

    def test_duplicate_label(self):
        self.one("x:\nNOP\nx:\nHLT", "E_DUP_LABEL", "duplicate label 'x' (first defined at line 1)", line=3)

    def test_branch_range(self):
        self.one("BR far\n" + "NOP\n" * 256 + "far: HLT", "E_BRANCH_RANGE",
                 "branch target out of range (offset 256)")
        self.one("top: NOP\n" + "NOP\n" * 255 + "BR top", "E_BRANCH_RANGE", line=257)

    def test_call_range(self):
        self.one(".equ BIG, 5000\nCALL BIG", "E_CALL_RANGE",
                 "call target 0x1388 exceeds 12-bit address", line=2)
        self.assertEqual(asm("CALL 4095"), [0x7FFF])
        self.one("CALL 4096", "E_CALL_RANGE")

    def test_syntax_errors(self):
        self.one("ADD R1 R2 R3", "E_SYNTAX", "expected ',' between operands")
        self.one("ADD R1,R2,", "E_SYNTAX", "empty operand")
        self.one("123abc", "E_SYNTAX")
        self.one("LD R1, R2", "E_SYNTAX")
        self.one("R1: NOP", "E_SYNTAX")
        self.one("LDI R1, R2", "E_SYNTAX")

    def test_program_size(self):
        self.assertTrue(assemble(".word " + ",".join(["0"] * 65536)).ok)
        self.one(".word " + ",".join(["0"] * 65537), "E_PROGRAM_SIZE", "program exceeds memory")

    def test_all_errors_reported_in_line_order_with_format(self):
        res = assemble("MUL R1,R2,R3\nNOP\nADD R1,R2\nLDI R9,1")
        self.assertEqual([d.line for d in res.errors], [1, 3, 4])
        self.assertEqual(res.errors[0].format("p.n16"),
                         "p.n16:1: error: E_UNKNOWN_OP: unknown mnemonic 'MUL'")


# ------------------------------------------------------- simulator behavior
class ProgramTests(unittest.TestCase):
    def test_sum(self):
        self.assertEqual(run((EX / "sum.n16").read_text()).text, "55\n")

    def test_max(self):
        src = (EX / "max.n16").read_text()
        for inp, out in [("7 12", "12\n"), ("9 3", "9\n"), ("-5 -8", "-5\n"), ("4 4", "4\n")]:
            with self.subTest(inp):
                self.assertEqual(run(src, inp.split()).text, out)

    def test_mul(self):
        sim = run((EX / "mul.n16").read_text())
        self.assertEqual(sim.text, "20\n")
        self.assertEqual(sim.regs[3], 20)

class FlagTests(unittest.TestCase):
    def flags(self, sim):
        return (sim.z, sim.n, sim.c, sim.v)

    def test_signed_overflow_on_add(self):
        sim = run("LDI R1,-1\nLDI R2,1\nSHR R1,R1,R2\nADDI R1,R1,1\nHLT")
        self.assertEqual(sim.regs[1], 0x8000)
        self.assertEqual(self.flags(sim), (0, 1, 0, 1))

    def test_carry_and_zero_on_add(self):
        sim = run("LDI R1,-1\nADDI R1,R1,1\nHLT")
        self.assertEqual((sim.regs[1], self.flags(sim)), (0, (1, 0, 1, 0)))

    def test_sub_borrow_equal_and_overflow(self):
        sim = run("LDI R1,3\nLDI R2,5\nSUB R3,R1,R2\nHLT")
        self.assertEqual((sim.regs[3], self.flags(sim)), (0xFFFE, (0, 1, 0, 0)))   # C=0: borrow
        sim = run("LDI R1,5\nLDI R2,5\nSUB R3,R1,R2\nHLT")
        self.assertEqual((sim.regs[3], self.flags(sim)), (0, (1, 0, 1, 0)))        # C=1: no borrow
        sim = run("LDI R1,1\nLDI R2,15\nSHL R1,R1,R2\nLDI R4,1\nSUB R3,R1,R4\nHLT")
        self.assertEqual((sim.regs[3], self.flags(sim)), (0x7FFF, (0, 0, 1, 1)))   # 0x8000-1

    def test_logic_ops_clear_carry_and_overflow(self):
        sim = run("LDI R1,-1\nADDI R1,R1,1\nLDI R1,0x5A\nLDI R2,0x3C\nAND R3,R1,R2\nHLT")
        self.assertEqual((sim.regs[3], sim.c, sim.v), (0x18, 0, 0))
        sim = run("LDI R1,0x5A\nLDI R2,0x3C\nOR R3,R1,R2\nXOR R4,R1,R2\nNOT R5,R1\nHLT")
        self.assertEqual((sim.regs[3], sim.regs[4], sim.regs[5]), (0x7E, 0x66, 0xFFA5))
        self.assertEqual((sim.n, sim.c, sim.v), (1, 0, 0))

    def test_shifts(self):
        base = "LDI R1,1\nLDI R2,15\nSHL R1,R1,R2\nADDI R1,R1,1\n"   # R1 = 0x8001
        sim = run(base + "LDI R2,1\nSHL R3,R1,R2\nHLT")
        self.assertEqual((sim.regs[3], sim.c), (0x0002, 1))
        sim = run(base + "LDI R2,1\nSHR R3,R1,R2\nHLT")
        self.assertEqual((sim.regs[3], sim.c), (0x4000, 1))            # logical, no sign fill
        sim = run(base + "LDI R2,15\nSHR R3,R1,R2\nHLT")
        self.assertEqual(sim.regs[3], 1)

    def test_shift_count_is_masked_to_four_bits(self):
        for count in (0, 16):
            with self.subTest(count):
                sim = run("LDI R1,5\nLDI R2,%d\nSHL R3,R1,R2\nHLT" % count)
                self.assertEqual((sim.regs[3], sim.c), (5, 0))

    def test_ldi_and_memory_ops_leave_flags_alone(self):
        sim = run("LDI R1,-1\nADDI R1,R1,1\nLDI R2,7\nST R2,[R0+20]\nLD R3,[R0+20]\nHLT")
        self.assertEqual(self.flags(sim), (1, 0, 1, 0))
        self.assertEqual(sim.regs[3], 7)


class BranchTests(unittest.TestCase):
    PAIRS = [(3, 5), (5, 3), (4, 4), (-1, 1), (1, -1), (-32768, 1), (1, -32768),
             (32767, -32768), (0, 0), (-5, -8)]

    def test_every_condition_against_python_reference(self):
        for br in ("BR", "BEQ", "BNE", "BLT", "BGE", "BHS", "BLO"):
            src = ("IN R1\nIN R2\nCMP R1,R2\n%s yes\nLDI R3,0\nOUT R3\nHLT\n"
                   "yes: LDI R3,1\nOUT R3\nHLT" % br)
            for a, b in self.PAIRS:
                ua, ub = a & 0xFFFF, b & 0xFFFF
                want = {"BR": True, "BEQ": a == b, "BNE": a != b, "BLT": a < b,
                        "BGE": a >= b, "BHS": ua >= ub, "BLO": ua < ub}[br]
                with self.subTest(br=br, a=a, b=b):
                    out = run(src, [str(a), str(b)]).text
                    self.assertEqual(out, "1\n" if want else "0\n")

    def test_cmp_does_not_modify_registers(self):
        sim = run("LDI R1,3\nLDI R2,5\nCMP R1,R2\nHLT")
        self.assertEqual((sim.regs[1], sim.regs[2]), (3, 5))


class StackMemoryIOTests(unittest.TestCase):
    def test_push_pop_lifo_and_sp_restored(self):
        sim = run("LDI R1,11\nLDI R2,22\nPUSH R1\nPUSH R2\nPOP R3\nPOP R4\nHLT")
        self.assertEqual((sim.regs[3], sim.regs[4], sim.sp), (22, 11, 0xFFFF))
        self.assertEqual(sim.mem[0xFFFE], 11)

    def test_stack_pointer_starts_at_ffff_and_grows_down(self):
        sim = run("LDI R1,9\nPUSH R1\nHLT")
        self.assertEqual((sim.sp, sim.mem[0xFFFE]), (0xFFFE, 9))

    def test_push_sp_pushes_old_value_and_pop_sp_loads_it(self):
        sim = run("PUSH SP\nHLT")
        self.assertEqual((sim.sp, sim.mem[0xFFFE]), (0xFFFE, 0xFFFF))
        sim = run("LDI R1,5\nPUSH R1\nPOP SP\nHLT")
        self.assertEqual(sim.sp, 5)

    def test_nested_calls(self):
        src = ("LDI R1,1\nCALL a\nOUT R1\nHLT\n"
               "a: ADDI R1,R1,1\nCALL b\nADDI R1,R1,1\nRET\n"
               "b: ADDI R1,R1,10\nRET")
        sim = run(src)
        self.assertEqual((sim.text, sim.sp), ("13\n", 0xFFFF))

    def test_address_wraparound(self):
        sim = run("LDI R2,77\nST R2,[R0-1]\nLD R3,[R0-1]\nHLT")
        self.assertEqual((sim.mem[0xFFFF], sim.regs[3]), (77, 77))

    def test_outc_and_out_formats(self):
        self.assertEqual(run("LDI R1,72\nOUTC R1\nLDI R1,105\nOUTC R1\nHLT").text, "Hi")
        self.assertEqual(run("LDI R1,-191\nOUTC R1\nHLT").text, "A")      # 0xFF41 & 0xFF
        self.assertEqual(run("LDI R1,-1\nOUT R1\nHLT").text, "-1\n")
        self.assertEqual(run("LDI R1,1\nLDI R2,15\nSHL R1,R1,R2\nOUT R1\nHLT").text, "-32768\n")

    def test_input_formats(self):
        src = "IN R1\nOUT R1\nIN R1\nOUT R1\nIN R1\nOUT R1\nHLT"
        self.assertEqual(run(src, ["0x10", "-3", "65535"]).text, "16\n-3\n-1\n")

    def test_code_and_data_share_memory(self):
        # overwrite the HLT-after-store with a NOP-then-HLT sequence via ST
        sim = run("LDI R1,-1\nADDI R1,R1,1\nST R1,[R0+3]\nNOP\nHLT")   # mem[3] <- 0 (ADD R0,R0,R0)
        self.assertEqual(sim.mem[3], 0)


# -------------------------------------------------------- runtime errors
class RuntimeErrorTests(unittest.TestCase):
    def fail(self, words, inputs=(), **kw):
        with self.assertRaises(SimError) as cm:
            Sim(words, inputs, **kw).run()
        return cm.exception

    def test_illegal_instructions(self):
        for w in (0xF001, 0x5E00, 0xE001, 0x6001, 0x6200, 0x000F, 0x9001, 0x8001, 0xC1FF):
            with self.subTest("0x%04X" % w):
                e = self.fail([w])
                self.assertEqual((e.code, e.pc), ("E_ILLEGAL", 0))
        self.assertEqual(str(self.fail([0xF001])),
                         "runtime error: E_ILLEGAL at PC=0x0000: illegal instruction 0xF001")

    def test_input_empty(self):
        e = self.fail(asm("NOP\nIN R1"))
        self.assertEqual((e.code, e.pc, e.msg), ("E_INPUT_EMPTY", 1, "IN executed with empty input"))

    def test_input_bad_token(self):
        self.assertEqual(self.fail(asm("IN R1"), ["abc"]).code, "E_INPUT_BAD")

    def test_step_limit(self):
        words = asm("l: BR l")
        sim = Sim(words, max_steps=1000)
        with self.assertRaises(SimError) as cm:
            sim.run()
        self.assertEqual((cm.exception.code, sim.steps), ("E_STEP_LIMIT", 1000))

    def test_pc_out_of_range_by_branch(self):
        e = self.fail(asm("BR -5"))
        self.assertEqual((e.code, e.pc), ("E_PC_RANGE", 0))

    def test_pc_runs_off_end_of_memory(self):
        e = self.fail([0xF000] * 65536)
        self.assertEqual((e.code, e.pc), ("E_PC_RANGE", 0xFFFF))

    def test_output_before_error_is_kept(self):
        sim = Sim(asm("LDI R1,7\nOUT R1\nIN R2"))
        with self.assertRaises(SimError):
            sim.run()
        self.assertEqual(sim.text, "7\n")

    def test_hlt_stops_and_counts_steps(self):
        sim = run("NOP\nNOP\nHLT\nOUT R1")
        self.assertEqual((sim.halted, sim.steps, sim.text), (True, 3, ""))


# ------------------------------------------------- decode / hex round trips
class RoundTripTests(unittest.TestCase):
    def test_every_16_bit_word_disassembles_to_itself(self):
        legal = 0
        for w in range(0x10000):
            if decode(w) is not None:
                legal += 1
            if (w >> 12) == 5:        # branches are pc-relative; test them at pc=300 below
                continue
            self.assertEqual(asm(disassemble(w, 0)), [w], "word 0x%04X" % w)
        self.assertEqual(legal, 27819)

    def test_branches_round_trip_at_nonzero_pc(self):
        pad = ".word " + ",".join(["0"] * 300) + "\n"
        for w in range(0x5000, 0x6000):
            self.assertEqual(asm(pad + disassemble(w, 300))[300], w, "word 0x%04X" % w)

    def test_hex_file_round_trip_and_format(self):
        words = asm((EX / "mul.n16").read_text())
        text = to_hex(words)
        self.assertEqual(text.splitlines()[0], "2205")
        self.assertEqual(load_hex(text), words)

    def test_load_hex_rejects_garbage(self):
        for bad in ("12G4\n", "123\n", "12345\n", "hello\n"):
            with self.subTest(bad), self.assertRaises(ValueError):
                load_hex(bad)
        self.assertEqual(load_hex("; header\n\n00FF ; c\n# x\n0100\n"), [0x00FF, 0x0100])


# --------------------------------------------------------------- CLI tests
class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def sh(self, script, *args, stdin=""):
        return subprocess.run([sys.executable, str(ROOT / script), *map(str, args)],
                              input=stdin, capture_output=True, text=True, cwd=str(ROOT))

    def test_assemble_then_simulate_each_example(self):
        cases = [("sum", "", "55\n"), ("max", "7 12", "12\n"), ("max", "9 3", "9\n"),
                 ("mul", "", "20\n")]
        for name, stdin, out in cases:
            with self.subTest(name + " " + stdin):
                hexf = self.dir / (name + ".hex")
                a = self.sh("n16asm.py", EX / (name + ".n16"), "-o", hexf)
                self.assertEqual(a.returncode, 0, a.stderr)
                s = self.sh("n16sim.py", hexf, stdin=stdin)
                self.assertEqual((s.returncode, s.stdout), (0, out))

    def test_assembler_error_output_and_exit_code(self):
        bad = self.dir / "bad.n16"
        bad.write_text("NOP\nMUL R1,R2,R3\nADD R1,R2\n")
        r = self.sh("n16asm.py", bad, "-o", self.dir / "o.hex")
        self.assertEqual(r.returncode, 1)
        self.assertIn("%s:2: error: E_UNKNOWN_OP: unknown mnemonic 'MUL'" % bad, r.stderr)
        self.assertIn("%s:3: error: E_OPERAND_COUNT: ADD expects 3 operands, got 2" % bad, r.stderr)
        self.assertFalse((self.dir / "o.hex").exists())

    def test_simulator_runtime_error_exit_code(self):
        hexf = self.dir / "in.hex"
        hexf.write_text("B200\nE000\n")
        r = self.sh("n16sim.py", hexf)
        self.assertEqual(r.returncode, 1)
        self.assertIn("runtime error: E_INPUT_EMPTY at PC=0x0000: IN executed with empty input", r.stderr)

    def test_simulator_rejects_bad_hex_and_missing_files(self):
        bad = self.dir / "bad.hex"
        bad.write_text("ZZZZ\n")
        self.assertEqual(self.sh("n16sim.py", bad).returncode, 2)
        self.assertEqual(self.sh("n16sim.py", self.dir / "nope.hex").returncode, 2)
        self.assertEqual(self.sh("n16asm.py", self.dir / "nope.n16").returncode, 2)

    def test_listing_and_trace_options(self):
        hexf, lst = self.dir / "s.hex", self.dir / "s.lst"
        self.sh("n16asm.py", EX / "sum.n16", "-o", hexf, "-l", lst)
        self.assertIn("0002  0250", lst.read_text())
        r = self.sh("n16sim.py", hexf, "--trace", "--dump")
        self.assertEqual(r.stdout, "55\n")
        self.assertIn("BNE 0x0002", r.stderr)
        self.assertIn("steps=", r.stderr)

    def test_max_steps_option(self):
        src = self.dir / "loop.n16"
        src.write_text("l: BR l\n")
        hexf = self.dir / "loop.hex"
        self.sh("n16asm.py", src, "-o", hexf)
        r = self.sh("n16sim.py", hexf, "--max-steps", "50")
        self.assertEqual(r.returncode, 1)
        self.assertIn("E_STEP_LIMIT", r.stderr)


if __name__ == "__main__":
    unittest.main()
