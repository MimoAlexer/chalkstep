"""Agreement, fault prefixes, an injected mismatch, and exact engine budgets."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import chalkstep as c
from chalkstep.crosscheck import _run, render_crosscheck

ROOT = Path(__file__).resolve().parents[1]
STACK = "print 7 - 2 * 3;"
DIVIDE = "input n;print n; print 12 / n;"


class CrosscheckTests(unittest.TestCase):
    def test_manual_work_and_exact_limits(self):
        result = c.crosscheck(STACK, {}, total_limit=18)
        self.assertEqual(result["work"], {"reference": 6, "vm": 8, "optimized": 4, "total": 18})
        self.assertEqual((result["status"], result["matched"], result["normal"]), ("agree", 1, 1))
        self.assertIsNone(result["first_fault"])
        for allowance in range(1, 18):
            report = c.crosscheck(STACK, {}, total_limit=allowance)
            self.assertEqual(report["status"], "inconclusive")
            self.assertEqual(report["work"]["total"], allowance)
            expected = "reference" if allowance < 6 else "vm" if allowance < 14 else "optimized"
            self.assertEqual(report["engine"], expected)
            self.assertEqual(report["reason"], "shared limit")
        self.assertEqual(c.crosscheck(STACK, {}, limit=7)["engine"], "vm")
        self.assertEqual(c.crosscheck(STACK, {}, limit=5)["engine"], "reference")
        self.assertEqual(c.crosscheck(STACK, {}, output_limit=0)["reason"], "output limit")

    def test_error_message_span_and_earlier_output(self):
        result = c.crosscheck(DIVIDE, {"n":(-2, 2)}, name="prefix")
        self.assertEqual((result["matched"], result["normal"], result["faults"]), (5, 4, 1))
        row = result["first_fault"]
        self.assertEqual((row["printed"], row["inputs"]), (1, {"n":0}))
        self.assertEqual(row["error"]["start"], DIVIDE.index("/"))
        self.assertEqual(row["error"]["name"], "prefix")
        self.assertIn("First matching fault", render_crosscheck(result))
        report = c.crosscheck("while 1 {}", {}, limit=10)
        self.assertEqual((report["status"], report["engine"]), ("inconclusive", "reference"))
        self.assertEqual(report["work"]["total"], 10)

    def test_detects_injected_disagreement_after_matching_prefix(self):
        def wrong_output(vm, inputs, allowance):
            result, error = _run(vm, inputs, allowance)
            if inputs["n"] == -1:
                result = c.Result(result.output[:1] + (999,), result.globals, result.steps)
            return result, error

        with patch("chalkstep.crosscheck._run", side_effect=wrong_output):
            report = c.crosscheck(DIVIDE, {"n":(-3, 3)})
        self.assertEqual(report["status"], "different")
        self.assertEqual(report["matched"], 2)  # 0 and 1
        self.assertEqual(report["inputs"], {"n":-1})
        self.assertEqual(report["difference"], {"field":"output[1]", "reference":-12, "actual":999})
        self.assertIn("vm differs at output[1]", render_crosscheck(report))

    def test_fault_prefix_and_position_are_independent_checks(self):
        def alternative(vm, inputs, allowance):
            result, error = _run(vm, inputs, allowance)
            return c.Result((5,), result.globals, result.steps), error
        with patch("chalkstep.crosscheck._run", side_effect=alternative):
            report = c.crosscheck(DIVIDE, {"n":(0,0)})
        self.assertEqual(report["difference"]["field"], "output[0]")

        def moved(vm, inputs, allowance):
            result, error = _run(vm, inputs, allowance)
            return result, c.ChalkError(error.phase, error.message, c.Span(0, 1))
        with patch("chalkstep.crosscheck._run", side_effect=moved):
            report = c.crosscheck(DIVIDE, {"n":(0,0)})
        self.assertEqual(report["difference"]["field"], "error")
        self.assertEqual(report["difference"]["actual"]["column"], 1)
        self.assertGreater(report["difference"]["reference"]["column"], 1)

    def test_injected_optimized_binding_change(self):
        def wrong_globals(vm, inputs, allowance):
            result, error = _run(vm, inputs, allowance)
            if len(vm.program.code) == 4:  # constant folded
                result = c.Result(result.output, {"v":-1}, result.steps)
            return result, error
        with patch("chalkstep.crosscheck._run", side_effect=wrong_globals):
            report = c.crosscheck("let v = 2 * 3;", {})
        self.assertEqual(report["engine"], "optimized")
        self.assertEqual(report["difference"]["field"], "globals.v")

    def test_grid_and_coverage_of_real_world_examples(self):
        source = (ROOT / "examples/shares.chalk").read_text(encoding="utf-8")
        report = c.crosscheck(source, {"amount":(-20,20), "parts":(-3,3)})
        self.assertEqual((report["matched"], report["faults"]), (287, 0))
        extreme = c.crosscheck(source, {"amount":(-(1 << 63), -(1 << 63)), "parts":(-1,0)})
        self.assertEqual(extreme["status"], "agree")
        self.assertEqual(extreme["first_fault"]["error"]["column"], 27)
        self.assertEqual(extreme["first_fault"]["printed"], 0)
        self.assertEqual(extreme["faults"], 1)
        self.assertEqual(c.crosscheck("input n; print n;", {"n":(0,4095)})["matched"], 4096)

    def test_input_validation_precedes_execution(self):
        for domains in ({}, {"n":(0,4096)}, {"n":(1,0)}, {"n":(False, 1)},
                        {"n":(-1,0),"extra":(0,0)}, {"n":(-(1<<63),1<<63)}):
            with self.assertRaises(ValueError):
                c.crosscheck(DIVIDE, domains)
        with self.assertRaises(c.ChalkError):
            c.crosscheck("print unknown;", {})
        with self.assertRaises(ValueError):
            c.crosscheck(STACK, {}, limit=True)
        with self.assertRaises(ValueError):
            c.crosscheck(STACK, {}, output_limit=-1)

    def test_extracted_cli_and_status_codes(self):
        def cli(*args, data=b"", status=0):
            proc = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "crosscheck", *args],
                                  input=data, cwd=ROOT, capture_output=True, timeout=30)
            self.assertEqual(proc.returncode, status, proc.stdout + proc.stderr)
            self.assertNotIn(b"Traceback", proc.stderr)
            return proc.stdout
        self.assertIn(b"matched=1/1", cli("examples/stack.chalk"))
        source = "examples/shares.chalk"
        result = json.loads(cli(source, "--range", "amount=-20..20", "--range", "parts=-3..3", "--json"))
        self.assertEqual(result["matched"], 287)
        report = json.loads(cli("-", "--json", "--range", "n=-2..2", data=DIVIDE.encode()))
        self.assertEqual(report["faults"], 1)
        self.assertIn(b"shared limit", cli("examples/stack.chalk", "--total-limit", "17", status=3))
        self.assertIn(b"output limit", cli("examples/stack.chalk", "--output-limit", "0", status=3))
        self.assertIn(b'"error"', cli("-", "--json", data=b"print ;", status=1))
        cli(source, "--range", "amount=1", status=2)
