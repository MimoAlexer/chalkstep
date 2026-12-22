"""Operator mutation preserves grouping, source coordinates and evidence boundaries."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

import chalkstep as c

ROOT = Path(__file__).resolve().parents[1]
AWARD = (ROOT / "examples/award.chalk").read_text(encoding="utf-8")
STRONG = (ROOT / "examples/award.tests.json").read_text(encoding="utf-8")
SMALL = (ROOT / "examples/award_small.tests.json").read_text(encoding="utf-8")


def suite(*cases):
    return json.dumps({"format": "chalkstep-tests/2",
                       "cases": [dict(name=f"trial {i}", **row) for i, row in enumerate(cases, 1)]})


def check(source, expected, **options):
    return c.mutate(source, suite({"output": expected}), **options)


class MutationTests(unittest.TestCase):
    def test_coverage_and_detection_are_different_measurements(self):
        original = c.compile_source(AWARD)
        self.assertTrue(c.run_suite(original, SMALL)["coverage"]["complete"])
        weak = c.mutate(AWARD, SMALL)
        self.assertEqual(weak["status"], "complete")
        self.assertEqual(weak["summary"]["survived"], 2)
        strong = c.mutate(AWARD, STRONG)
        self.assertEqual(strong["summary"]["detected"], 2)
        self.assertEqual(strong["baseline"]["steps"], 82)
        self.assertEqual([(r["line"], r["column"], r["original"], r["replacement"], r["case"])
                          for r in strong["mutants"]],
                         [(5, 14, "&&", "||", "unfinished"), (5, 23, ">=", ">", "threshold")])
        self.assertEqual(strong["summary"]["steps"],
                         sum(r["steps"] for r in [strong["baseline"], *strong["mutants"]]))
        self.assertEqual(c.compile_source(AWARD), original)

    def test_every_binary_operator_and_no_unary_signs(self):
        program = ("input a; input b; print a+b; print a-b; print a*b; print -a/b; print -a%b; "
                   "print a<b; print a<=b; print a>b; print a>=b; print a==b; print a!=b; "
                   "print 0&&1; print 1||0;")
        cases = suite({"inputs": {"a": 7, "b": 3},
                       "output": [10, 4, 21, -2, -1, 0, 0, 1, 1, 0, 1, 0, 1]},
                      {"inputs": {"a": 3, "b": 3},
                       "output": [6, 0, 9, -1, 0, 0, 1, 0, 1, 1, 0, 0, 1]},
                      {"inputs": {"a": 1, "b": 3},
                       "output": [4, -2, 3, 0, -1, 1, 1, 0, 0, 0, 1, 0, 1]})
        report = c.mutate(program, cases)
        self.assertEqual(report["summary"]["detected"], 13)
        self.assertEqual([row["replacement"] for row in report["mutants"]],
                         ["-", "+", "/", "*", "/", "<=", "<", ">=", ">", "!=", "==", "||", "&&"])
        zero = check("print -1;", [-1])
        self.assertEqual(zero["status"], "complete")
        self.assertEqual(zero["mutants"], [])
        self.assertEqual(zero["summary"]["operators"], 0)

    def test_token_locations_untouched_grouping_and_comment_boundary(self):
        source = "// λ🙂 -- >=\r\ninput x;\r\n\tprint -x<=-2 && x!=0; // +\r\n"
        rows = c.mutate(source, suite({"inputs": {"x": 2}, "output": [1]}))["mutants"]
        self.assertEqual([(r["line"], r["column"], r["start"], r["end"]) for r in rows],
                         [(3, 10, 32, 34), (3, 15, 37, 39), (3, 19, 41, 43)])
        rows = check("print 1 && 0 && 0;", [0])["mutants"]
        self.assertEqual([r["status"] for r in rows], ["survived", "survived"])
        row, = check("print 8*// keep\n2;", [16])["mutants"]
        self.assertEqual(row["difference"]["actual"], 4)
        rows = c.mutate("let x = 1<9; print 1/0;",
                        suite({"error": {"phase": "runtime", "column": 21}}))["mutants"]
        self.assertEqual([r["status"] for r in rows], ["survived", "detected"])

    def test_all_inline_copies_and_unused_definitions(self):
        source = "fn f(x) = x + 1; fn unused(x) = x * 0; print f(1) - f(4);"
        # Both calls change by -2, so the subtraction still produces -3.
        rows = check(source, [-3])["mutants"]
        self.assertEqual([r["status"] for r in rows], ["survived", "survived", "detected"])
        self.assertEqual([r["original"] for r in rows], ["+", "*", "-"])

    def test_short_circuit_and_runtime_expectations(self):
        rows = check("print 0 && 8 / 0;", [0])["mutants"]
        self.assertEqual(rows[0]["difference"]["actual"]["column"], 14)
        self.assertEqual(rows[1]["status"], "survived")
        row, = check("print -9223372036854775808 % -1;", [0])["mutants"]
        self.assertIn("overflow", row["difference"]["actual"]["message"])
        code = "let x=3+1; print 0;"
        self.assertEqual(check(code, [0])["summary"]["survived"], 1)
        for field in ("bindings", "globals"):
            row, = c.mutate(code, suite({"output": [0], field: {"x": 4}}))["mutants"]
            self.assertEqual(row["difference"]["field"], field + ".x")

    def test_baseline_gate_and_missing_resources(self):
        bad = check("print 3-2;", [0])
        self.assertEqual((bad["status"], bad["mutants"]), ("baseline-failed", []))
        for budget in (1, 6, 10):
            action = check("print 3-2;", [1], total_limit=budget)
            self.assertEqual((action["status"], action["summary"]["steps"]), ("inconclusive", budget))
            self.assertEqual(action["summary"]["detected"] + action["summary"]["survived"], 0)
        all_done = check("print 3-2;", [1], total_limit=12)
        self.assertEqual((all_done["status"], all_done["summary"]["steps"]), ("complete", 12))
        denied = check("if 1==0 { print 4; }", [], output_limit=0)["mutants"][0]
        self.assertEqual(denied["status"], "inconclusive")
        self.assertEqual(denied["interruption"]["reason"], "output limit")
        timed_out = check("print 1+1;", [2], limit=1)
        self.assertEqual(timed_out["baseline"]["status"], "inconclusive")
        self.assertEqual(timed_out["mutants"], [])
        with self.assertRaisesRegex(c.ChalkError, "without expected limits"):
            c.mutate("while 1 {}", suite({"error": {"phase": "limit"}}))

    def test_timeout_does_not_hide_a_later_definite_detection(self):
        source = "input n; while n > 0 { n=n-1; if n == 3 { break; } } print n;"
        first = {"inputs": {"n": 4}, "output": [3]}
        second = {"inputs": {"n": 1}, "output": [0]}
        changed = c.mutate(source, suite(first), limit=80)["mutants"][1]
        self.assertEqual((changed["original"], changed["status"]), ("-", "inconclusive"))
        more = c.mutate(source, suite(first, second), limit=80)["mutants"][1]
        self.assertEqual((more["status"], more["case"], more["limited"]), ("detected", "trial 2", 1))
        self.assertEqual(more["steps"], 119)

    def test_cap_and_invalid_options(self):
        trial = c.mutate(AWARD, STRONG, max_mutants=1)
        self.assertEqual(trial["status"], "inconclusive")
        self.assertEqual((trial["summary"]["untested"], trial["summary"]["reason"]),
                         (1, "operator cap"))
        for value in (False, 0, 129, 3.0, "1"):
            with self.assertRaises(ValueError):
                c.mutate(AWARD, STRONG, max_mutants=value)

    def test_entry_point_and_exit_codes(self):
        def cli(*args, stdin="", status=0):
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "mutate", *args],
                                    cwd=ROOT, text=True, input=stdin, capture_output=True, timeout=25)
            self.assertEqual(result.returncode, status, result.stderr + result.stdout)
            self.assertNotIn("Traceback", result.stderr)
            return result.stdout

        path = "examples/award.chalk"
        strong = cli(path, "-", "--strict", "--json", stdin=STRONG)
        self.assertEqual(json.loads(strong), c.mutate(AWARD, STRONG))
        text = cli(path, "examples/award_small.tests.json", "--strict", status=3)
        self.assertIn("5:23  >= -> >  survived", text)
        failure = cli("examples/buggy_award.chalk", "-", "--json", stdin=STRONG, status=1)
        self.assertEqual(json.loads(failure)["status"], "baseline-failed")
        cli(path, "-", "--max-mutants", "1", stdin=STRONG, status=3)
        cli("-", "-", status=2)
        cli(path, "-", "--max-mutants", "129", stdin=STRONG, status=2)
        error = json.loads(cli(path, "-", "--json", stdin='{}', status=1))["error"]
        self.assertEqual((error["phase"], error["name"]), ("suite", "-"))
