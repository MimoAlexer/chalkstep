"""Confirm a recorded difference survives the trip through the lesson format."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chalkstep import ChalkError, compare_programs, compile_source, load_cases, record_suite, run_suite
from chalkstep.record import input_rows

ROOT = Path(__file__).resolve().parents[1]


def cli(*args, data="", status=0):
    proc = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *map(str, args)],
                          cwd=ROOT, input=data, capture_output=True, text=True, timeout=20)
    if proc.returncode != status or "Traceback" in proc.stderr:
        raise AssertionError((args, proc.stdout, proc.stderr))
    return proc


class RecordingTests(unittest.TestCase):
    def test_record_success_runtime_recovery_and_fresh_state(self):
        src = "input n; n=n-1; print 5; print 17 / n;"
        rows = [{"n": 3}, {"n": 1}, {"n": -1}, {"n": 3}]
        program = compile_source(src)
        data = record_suite(program, iter(rows))
        cases = load_cases(data)
        self.assertEqual(cases[0].output, (5, 8))
        self.assertIsNone(cases[1].output)
        self.assertEqual(cases[1].error, {"phase": "runtime", "message": "division by zero"})
        self.assertEqual(cases[2].output, (5, -8))
        self.assertEqual([c.inputs for c in cases], rows)
        self.assertEqual(data, record_suite(compile_source(src, optimize=True), rows))
        self.assertEqual(run_suite(compile_source("\n" + src), data)["summary"]["passed"], 4)
        self.assertEqual(json.loads(data)["format"], "chalkstep-tests/1")

    def test_full_namespace_including_empty_extra_missing_and_different_names(self):
        p = compile_source("let x = 1;")
        suite = record_suite(p, [{}], include_globals=True)
        self.assertTrue(load_cases(suite)[0].exact_bindings)
        self.assertEqual(json.loads(suite)["format"], "chalkstep-tests/2")
        for src, field, expected, actual in (
            ("let x=1; let extra=0;", "extra", "absent", 0),
            ("", "x", 1, "absent"),
            ("let x=2;", "x", 1, 2),
        ):
            report = run_suite(compile_source(src), suite)
            self.assertEqual(report["cases"][0]["difference"],
                             {"field": "globals." + field, "expected": expected, "actual": actual})
        self.assertEqual(run_suite(p, suite)["summary"]["passed"], 1)
        empty = record_suite(compile_source(""), [{}], include_globals=True)
        self.assertEqual(run_suite(p, empty)["summary"]["failed"], 1)
        subset = empty.replace('"globals"', '"bindings"')
        self.assertEqual(run_suite(p, subset)["summary"]["passed"], 1)

    def test_reject_ambiguous_or_malformed_exact_bindings(self):
        row = {"name": "case", "output": [], "globals": {}}
        for version, fields in ((1, row), (3, row), (2, row | {"bindings": {}}),
                                (2, row | {"globals": {"x": True}}),
                                (2, {"name": "case", "error": {"phase": "runtime"}, "globals": {}})):
            with self.assertRaises(ChalkError):
                load_cases(json.dumps({"format": f"chalkstep-tests/{version}", "cases": [fields]}))

    def test_capture_is_optional_and_reuses_the_completed_pair(self):
        for src, wrong, exact in (
            ("print 2; print 1;", "print 2;", False),
            ("assert 0;", "print 0;", False),
            ("print 5; print 1/0;", "assert 0;", True),
            ("", "let y=4;", True),
            ("let x=1;", "", True),
            ("print 1;", "print 1 / 0;", False),
        ):
            left, right = map(compile_source, (src, wrong))
            plain = compare_programs(left, right, {}, include_globals=exact)
            # A fault needs permission to attempt the failing instruction,
            # though that instruction is never committed or charged.
            needs_attempt = isinstance(plain["difference"]["right"], dict)
            report = compare_programs(left, right, {}, include_globals=exact, capture=True,
                                      total_limit=plain["steps"] + int(needs_attempt))
            data = report.pop("suite")
            self.assertEqual(plain, report)
            self.assertEqual(load_cases(data)[0].name, "counterexample")
            self.assertEqual(run_suite(left, data)["summary"]["passed"], 1)
            self.assertEqual(run_suite(right, data)["summary"]["failed"], 1)
        self.assertNotIn("suite", compare_programs(left, left, {}, capture=True))
        self.assertNotIn("suite", compare_programs(left, right, {}, limit=1, capture=True))
        with self.assertRaises(TypeError):
            compare_programs(left, right, {}, capture=1)

    def test_input_cost_count_size_and_output_limits(self):
        program = compile_source("input x; print x;")
        for bad in ([], [{}], [None], [{"x": 1}, {"x": False}], [{"x": 0}] * 257):
            with self.assertRaises(ChalkError) as caught:
                record_suite(program, bad)
            self.assertEqual(caught.exception.phase, "record")
        with self.assertRaises(TypeError):
            record_suite(program, [{"x": 7}], include_globals=1)
        for limits in ({"limit": 1}, {"total_limit": 7}):
            with self.assertRaises(ChalkError):
                record_suite(program, [{"x": 2}] * 2, **limits)
        many = compile_source("let n=4097; while n { print n; n=n-1; }")
        with self.assertRaisesRegex(ChalkError, "4096"):
            record_suite(many, [{}])
        # Exceed the encoded byte cap with relatively few instructions.
        names = [f"i{i:063}" for i in range(200)]
        large = compile_source("".join("input " + name + ";" for name in names))
        with self.assertRaisesRegex(ChalkError, "1 MiB"):
            record_suite(large, [dict.fromkeys(names, -(2**63))] * 32, include_globals=True)

    def test_stream_decoding_and_overflow_rows(self):
        for raw in (b"\n", b'{"x":1,"x":2}', b'\xff', b'[]', b'{"x":1.0}', b' ' * 65537):
            with self.assertRaisesRegex(ChalkError, "row 2"):
                list(input_rows(io.BytesIO(b"{}\n" + raw)))
        many = input_rows(io.BytesIO(b"{}\n" * 257))
        with self.assertRaisesRegex(ChalkError, "256"):
            record_suite(compile_source(""), many)
        self.assertEqual(len(load_cases(record_suite(compile_source(""), [{}] * 256))), 256)

    def test_cli_correctness_failures_and_exclusive_paths(self):
        div, rows = "examples/divide.chalk", "examples/divisions.jsonl"
        suite = cli("record", div, rows, "--optimize").stdout
        self.assertIn("3/3 passed", cli("test", div, "-", data=suite).stdout)
        cli("record", "-", "-", status=2)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "saved case.json"
            bytecode = Path(folder) / "division.chb"
            cli("compile", div, "-o", bytecode)
            self.assertEqual(cli("record", bytecode, rows, "--bytecode").stdout, suite)
            half = '{"numerator":1,"denominator":2}\n{}\n'
            bad = cli("record", div, "-", "-o", target, data=half, status=1)
            self.assertIn("row 2", bad.stderr)
            self.assertFalse(target.exists())
            self.assertEqual(cli("record", div, "-", data=half, status=1).stdout, "")
            cli("record", div, rows, "-o", target)
            cli("record", div, rows, "--globals", "-o", target, status=2)
            self.assertEqual(target.read_text(encoding="utf-8"), suite)

    def test_cli_counterexample_only_on_difference(self):
        left, right = "examples/award.chalk", "examples/buggy_award.chalk"
        options = ["--range", "score=74..76", "--range", "completed=1"]
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "saved suite.json"
            args = [*options, "--save-case", out, "--globals"]
            cli("compare", left, right, *args, "--limit", "1", status=3)
            cli("compare", left, left, *args)
            self.assertFalse(out.exists())
            saved = cli("compare", left, right, *args, "--json", status=1)
            result = json.loads(saved.stdout)
            self.assertEqual(result["saved_case"], str(out))
            self.assertNotIn("suite", result)
            self.assertEqual(result["inputs"], {"score": 75, "completed": 1})
            cli("test", left, out)
            cli("test", right, out, status=1)
            before = out.read_bytes()
            cli("compare", right, left, *args, status=2)
            self.assertEqual(before, out.read_bytes())
