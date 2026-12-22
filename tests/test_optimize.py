"""Check the optimized code itself and the public compiler switches."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chalkstep import (
    ChalkError, Machine, compare_optimization, compile_source, dumps, loads,
    run, verify,
)
from tests.test_differential import generate, observe

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "examples/discount.chalk").read_text(encoding="utf-8")


class OptimizationTests(unittest.TestCase):
    def test_teaching_report_is_accurate(self):
        diff = compare_optimization(SOURCE)
        self.assertEqual(diff.original, compile_source(SOURCE))
        self.assertEqual(diff.optimized, compile_source(SOURCE, optimize=True))
        self.assertEqual((len(diff.original.code), len(diff.optimized.code)), (55, 38))
        self.assertEqual(verify(diff.original).max_stack, 5)
        self.assertEqual(verify(diff.optimized).max_stack, 3)
        self.assertEqual(len(diff.rewrites), 6)
        for item in diff.rewrites:
            self.assertEqual(SOURCE[item.span.start:item.span.end], item.operator)
        cases = {"items": 1000}
        before, after = (Machine(p, inputs=cases).run() for p in (diff.original, diff.optimized))
        self.assertEqual((before.steps, after.steps), (28028, 18025))
        self.assertEqual(before.output, (7507500,))
        self.assertEqual(before.globals, after.globals)
        self.assertEqual(after.output, before.output)
        self.assertEqual(run(SOURCE, optimize=True, inputs=cases), after)
        # The same instruction limit may stop one version earlier than the other.
        with self.assertRaisesRegex(ChalkError, "limit"):
            run(SOURCE, inputs=cases, limit=20_000)
        self.assertEqual(run(SOURCE, optimize=True, inputs=cases, limit=20_000), after)

    def test_marker_and_proof_equivalence_on_generated_programs(self):
        changed = 0
        for i, source in enumerate(generate(seed=914, count=500)):
            diff = compare_optimization(source)
            a = diff.original
            b = loads(dumps(diff.optimized))
            with self.subTest(sample=i):
                self.assertEqual(a.slots, b.slots)
                self.assertEqual(a.inputs, b.inputs)
                self.assertEqual([ins.span for ins in a.code if ins.op == "MARK"],
                                 [ins.span for ins in b.code if ins.op == "MARK"])
                self.assertLessEqual(len(b.code), len(a.code))
                self.assertLessEqual(verify(b).max_stack, verify(a).max_stack)
                self.assertEqual(observe(lambda: Machine(a).run()), observe(lambda: Machine(b).run()))
            changed += b.code != a.code
        self.assertGreater(changed, 300)

    def test_cli_flags_and_saved_optimized_artifact(self):
        def call(*args, status=0):
            proc = subprocess.run([sys.executable, "-m", "chalkstep", *map(str, args)],
                                  cwd=ROOT, text=True, input="", capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, status, (proc.stdout, proc.stderr))
            return proc
        example = "examples/discount.chalk"
        report = json.loads(call("optimize", example, "--json").stdout)
        self.assertEqual(report["instructions_after"], 38)
        self.assertEqual(call("run", example, "--input", "items=10", "--optimize").stdout, "825\n")
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "saved.chb"
            call("compile", example, "--optimize", "-o", saved)
            call("verify", saved)
            self.assertEqual(len(loads(saved.read_text()).code), 38)
            self.assertEqual(call("exec", saved, "--input", "items=10").stdout, "825\n")
            call("disasm", saved, "--bytecode", "--optimize", status=2)
        call("run", example, "--optimize", "--reference", status=2)
        call("graph", "examples/join.csa", "--asm", "--optimize", status=2)
