"""The assembly frontend is separate from the compiler but shares its verifier."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chalkstep import (
    ChalkError, Machine, Program, Span, Instruction, assemble, compile_source, dumps,
    loads, to_assembly, verify,
)
from tests.test_differential import generate

ROOT = Path(__file__).resolve().parents[1]


def instructions(program):
    return [(ins.op, ins.arg) for ins in program.code]


class AssemblyTests(unittest.TestCase):
    def test_sum_with_back_and_forward_labels(self):
        text = (ROOT / "examples/sum.csa").read_text(encoding="utf-8")
        program = assemble(text)
        self.assertEqual(program.inputs, ("n",))
        self.assertEqual(verify(program).max_stack, 2)
        for n in (0, 1, 2, 10, 100):
            vm = Machine(program, inputs={"n": n})
            self.assertEqual(vm.run().output, (n * (n + 1) // 2,))
        self.assertEqual(program, loads(dumps(program)))
        machine = Machine(program, inputs={"n": 5})
        with self.assertRaises(ValueError):
            machine.add_breakpoint(11)  # Labels are not executable.
        machine.add_breakpoint(12)
        self.assertEqual(machine.resume(), "breakpoint")
        self.assertEqual(machine.variables, {"n": 5, "total": 0})

    def test_generated_round_trip_preserves_code_slots_and_proof(self):
        for i, source in enumerate(generate(seed=2187, count=100)):
            with self.subTest(i=i):
                original = compile_source(source)
                text = to_assembly(original)
                rebuilt = assemble(text)
                self.assertEqual(instructions(rebuilt), instructions(original))
                self.assertEqual(rebuilt.slots, original.slots)
                self.assertEqual(verify(rebuilt), verify(original))
                self.assertEqual(to_assembly(rebuilt), text)
                a, b = Machine(original), Machine(rebuilt)
                try:
                    result = a.run()
                except ChalkError as exc:
                    with self.assertRaises(ChalkError) as replay:
                        b.run()
                    self.assertEqual(replay.exception.message, exc.message)
                    self.assertEqual((a.pc, a.stack, a.slots), (b.pc, b.stack, b.slots))
                else:
                    self.assertEqual(b.run(), result)

    def test_error_positions_and_syntax(self):
        for text, token in [
            ("// 🎵\r\n  JUMP nowhere  // bad", "nowhere"),
            ("PUSH 1\nPUSH 9223372036854775808\n", "9223372036854775808"),
            ("JZ -1", "-1"), ("LOAD 0", "0"), ("STORE 3", "3"),
            ("foo:\nfoo:\nHALT", "foo:"), ("HALT\nx:", "x:"),
            ("x:\n.slot x\nHALT", ".slot"), ("CALL danger", "CALL"),
            ("HALT 1", "HALT 1"), ("PUSH", "PUSH"),
            (".slot if\nHALT", "if"), ("MARK\n.slot x", ".slot"),
        ]:
            with self.subTest(text=text):
                with self.assertRaises(ChalkError) as caught:
                    assemble(text)
                start = text.rindex(token)
                self.assertEqual(caught.exception.span, Span(start, start + len(token)))
                self.assertEqual(caught.exception.phase, "assemble")

    def test_verification_cannot_be_skipped(self):
        for text in ("HALT\nHALT", "NEG\nHALT", "PUSH 1\nHALT",
                     ".slot x\nLOAD 0\nPRINT\nHALT", "loop:\nJUMP loop"):
            with self.assertRaises(ChalkError) as caught:
                assemble(text)
            self.assertEqual(caught.exception.phase, "verify")
        text = (ROOT / "examples/bad_join.csa").read_text(encoding="utf-8")
        with self.assertRaises(ChalkError) as caught:
            assemble(text)
        self.assertEqual(caught.exception.phase, "verify")
        self.assertIn(caught.exception.message.split(": ", 1)[-1].split()[0],
                      ("inconsistent", "stack"))
        fixed = assemble(text.replace("missing:\nMARK", "missing:\nPUSH 0"))
        for flag in (1, 0):
            self.assertEqual(Machine(fixed, inputs={"flag": flag}).run().output, (flag,))

    def test_assembly_size_bound_and_large_listing(self):
        with self.assertRaisesRegex(ChalkError, "source limit"):
            assemble(" " * 65_537)
        marker = Instruction("MARK", None, Span(0, 0))
        halt = Instruction("HALT", None, Span(0, 0))
        with self.assertRaisesRegex(ChalkError, "source limit"):
            to_assembly(Program("", (marker,) * 14_000 + (halt,), ()))

    def test_assembly_cli_round_trip(self):
        def call(*args, text="", expected=0):
            proc = subprocess.run([sys.executable, "-m", "chalkstep", *map(str, args)],
                                  cwd=ROOT, text=True, input=text, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, expected, proc.stderr)
            return proc
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / "assembled.chb"
            text = call("disasm", "examples/gcd.chalk", "--asm").stdout
            call("assemble", "-", "-o", file, text=text)
            self.assertEqual(call("exec", file).stdout, "21\n")
            self.assertEqual(call("disasm", file, "--bytecode", "--asm").stdout, text)
            self.assertEqual(json.loads(file.read_text())["source"], text)
            call("assemble", "examples/sum.csa", "-o", file, expected=2)
            invalid = Path(temp) / "broken.chb"
            bad = call("assemble", "examples/bad_join.csa", "-o", invalid, expected=1)
            self.assertIn("verify", bad.stderr)
            self.assertFalse(invalid.exists())
