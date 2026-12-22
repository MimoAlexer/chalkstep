"""Data-driven lesson checks, diagnostics, coverage and budget isolation."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chalkstep import ChalkError, compile_source, load_cases, run_suite

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def read(name):
    return (EXAMPLES / name).read_text(encoding="utf-8")


def suite(*cases):
    return json.dumps({"format": "chalkstep-tests/1", "cases": cases})


class LessonTests(unittest.TestCase):
    def test_boundary_bug_is_found_even_with_full_coverage(self):
        data = read("award.tests.json")
        for optimize in (False, True):
            correct = compile_source(read("award.chalk"), optimize=optimize)
            buggy = compile_source(read("buggy_award.chalk"), optimize=optimize)
            good = run_suite(correct, data)
            bad = run_suite(buggy, data)
            self.assertTrue(good["coverage"]["complete"])
            self.assertTrue(bad["coverage"]["complete"])
            self.assertEqual(good["summary"]["passed"], 5)
            self.assertEqual(bad["summary"]["passed"], 4)
            problem, = [r for r in bad["cases"] if r["status"] == "fail"]
            self.assertEqual(problem["name"], "threshold")
            self.assertEqual(problem["difference"],
                             {"field": "output[0]", "expected": 1, "actual": 0})
            self.assertEqual(run_suite(correct, data, case="just below")["summary"]["total"], 1)

    def test_first_difference_is_precise(self):
        program = compile_source("let x = 3; print x; print x + 1;")
        data = suite({"name": "extra", "output": [3]},
                     {"name": "short", "output": [3, 4, 5]},
                     {"name": "wrong", "output": [3, 0]},
                     {"name": "missing", "output": [3, 4], "bindings": {"y": 8}},
                     {"name": "no fault", "error": {"phase": "runtime"}})
        rows = run_suite(program, data)["cases"]
        self.assertEqual([row["difference"]["field"] for row in rows],
                         ["output[1]", "output[2]", "output[1]", "bindings.y", "error"])
        self.assertEqual(rows[0]["difference"]["expected"], "end")
        self.assertEqual(rows[1]["difference"]["actual"], "end")
        self.assertEqual(rows[3]["difference"]["actual"], "missing")

    def test_expected_runtime_locations_and_order(self):
        program = compile_source(read("divide.chalk"))
        data = read("divide.tests.json")
        report = run_suite(program, data)
        self.assertEqual(report["summary"]["passed"], 3)
        self.assertEqual(report["cases"][1]["error"]["column"], 17)
        altered = data.replace('"column": 17', '"column": 16')
        fault = run_suite(program, altered)["cases"][1]
        self.assertEqual(fault["difference"]["field"], "error.column")
        failure = run_suite(compile_source("assert 0;"), suite({"name": "fail", "output": []}))
        self.assertEqual(failure["cases"][0]["difference"]["field"], "execution")

    def test_aggregate_exhaustion_never_counts_as_expected_per_case_limit(self):
        program = compile_source("while 1 {}")
        data = suite(*({"name": f"loop {i}", "error": {"phase": "limit"}} for i in range(3)))
        report = run_suite(program, data, limit=12, total_limit=20)
        self.assertEqual([r["status"] for r in report["cases"]], ["pass", "fail", "skipped"])
        self.assertEqual(report["cases"][1]["difference"]["field"], "budget")
        self.assertEqual(report["summary"]["steps"], 20)

    def test_suite_schema_and_duplicate_fields(self):
        one = {"name": "row", "output": []}
        for bad in ("{", "[]", "{}", suite(), suite(one, one), "x"*1048577,
                    suite(*[{"name": str(i), "output": []} for i in range(257)]),
                    suite(one).replace('"name":', '"name":"other","name":')):
            with self.assertRaises(ChalkError) as caught:
                load_cases(bad)
            self.assertEqual(caught.exception.phase, "suite")
        for wrong in ({"name": ""}, {"name": " bad"}, {"name": "\x1b[2J"},
                      {"output": None}, {"output": [True]}, {"output": [2**63]},
                      {"output": [0] * 4097}, {"error": {"phase": "runtime"}},
                      {"callback": "x"}, {"inputs": []}, {"bindings": {"n": False}}):
            with self.assertRaises(ChalkError):
                load_cases(suite(one | wrong))
        for error in (None, {}, {"phase": "io"}, {"phase": "runtime", "column": 0},
                      {"phase": "limit", "pattern": ".*"}, {"phase": "limit", "line": True}):
            with self.assertRaises(ChalkError):
                load_cases(suite({"name": "bad", "error": error}))
        with self.assertRaisesRegex(ChalkError, "no case"):
            run_suite(compile_source(""), suite(one), case="absent")

    def test_lesson_cli_and_bytecode(self):
        def cli(*args, data="", status=0):
            res = subprocess.run([sys.executable, "-m", "chalkstep", *map(str, args)],
                                 cwd=ROOT, text=True, input=data, capture_output=True, timeout=15)
            self.assertEqual(res.returncode, status, res.stderr)
            self.assertNotIn("Traceback", res.stderr)
            return res.stdout
        source = "examples/award.chalk"
        tests = "examples/award.tests.json"
        cli("test", source, tests, "--case", "threshold", "--require-complete", status=3)
        cli("test", "-", "-", status=2)
        malformed = cli("test", source, "-", "--json", data='{"oops": 1}', status=1)
        self.assertEqual(json.loads(malformed)["error"]["phase"], "suite")
        cli("test", source, "-", data='{"oops": 1}', status=1)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "submission.chb"
            cli("compile", source, "-o", target)
            recorded = cli("test", target, "-", "--bytecode", "--json", data=read("award.tests.json"))
            direct = cli("test", source, tests, "--json")
            self.assertEqual(json.loads(direct), json.loads(recorded))
