"""A complete search can expand a suite without changing existing assertions."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import chalkstep as c


ROOT = Path(__file__).resolve().parents[1]
AWARD = (ROOT / "examples/award.chalk").read_text(encoding="utf-8")
SMALL = (ROOT / "examples/award_small.tests.json").read_text(encoding="utf-8")
GRID = {"score": (0, 100), "completed": (0, 1)}


def suite(*rows):
    return json.dumps({"format": "chalkstep-tests/1", "cases": rows})


class StrengthTests(unittest.TestCase):
    def test_suggestions_replay_and_preserve_the_original_suite(self):
        report = c.strengthen(AWARD, SMALL, GRID, capture=True)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["survey"], c.mutate(AWARD, SMALL))
        self.assertEqual([p["compared"] for p in report["searches"]], [3, 153])
        self.assertEqual(report["summary"]["steps"], 5734)
        self.assertEqual([s["inputs"] for s in report["suggestions"]],
                         [{"completed": 1, "score": 0}, {"completed": 1, "score": 75}])
        combined = report["suite"]
        self.assertEqual(json.loads(combined)["cases"][:2], json.loads(SMALL)["cases"])
        self.assertEqual(c.run_suite(c.compile_source(AWARD), combined)["summary"]["passed"], 4)
        self.assertEqual(c.mutate(AWARD, combined)["summary"]["detected"], 2)
        repeated = c.strengthen(AWARD, combined, GRID, capture=True)
        self.assertEqual(repeated["suggestions"], [])
        self.assertNotIn("suite", repeated)

    def test_equal_targets_share_a_single_named_case(self):
        source = "input a; print a > 0; print a <= 0;"
        start = suite({"name": "operator 1:18", "inputs": {"a": 1}, "output": [1, 0]})
        hit = c.strengthen(source, start, {"a": (-5, 5)}, capture=True)
        self.assertEqual(hit["summary"]["found"], 2)
        item, = hit["suggestions"]
        self.assertEqual(item["name"], "operator 1:18 (2)")
        self.assertEqual(item["inputs"], {"a": 0})
        self.assertEqual([p["case"] for p in hit["searches"]], [item["name"]] * 2)
        self.assertEqual(len(item["sites"]), 2)
        self.assertEqual(len(c.load_cases(hit["suite"])), 2)
        self.assertEqual(c.mutate(source, hit["suite"])["summary"]["detected"], 2)

    def test_global_comparison_can_extend_a_preexisting_input(self):
        source = "let a=4+1; print 0;"
        original = suite({"name": "print only", "output": [0]})
        limited = c.strengthen(source, original, {}, capture=True)
        self.assertEqual(limited["summary"]["agree"], 1)
        self.assertNotIn("suite", limited)
        exact = c.strengthen(source, original, {}, capture=True, include_globals=True)
        data = json.loads(exact["suite"])
        self.assertEqual(data["format"], "chalkstep-tests/2")
        self.assertNotIn("globals", data["cases"][0])
        self.assertEqual(data["cases"][1]["globals"], {"a": 5})
        self.assertEqual(c.mutate(source, exact["suite"])["summary"]["detected"], 1)

    def test_capture_the_original_runtime_fault(self):
        source = "input x; print 0 / x;"
        original = suite({"name": "nonzero", "inputs": {"x": 1}, "output": [0]})
        report = c.strengthen(source, original, {"x": (-1, 1)}, capture=True)
        self.assertEqual(report["searches"][0]["difference"]["field"], "error")
        case = c.load_cases(report["suite"])[1]
        self.assertEqual(case.error, {"phase": "runtime", "message": "division by zero"})
        self.assertEqual(c.mutate(source, report["suite"])["summary"]["detected"], 1)

    def test_no_premature_or_truncated_export(self):
        broken = AWARD.replace(">= 75", "> 76")
        report = c.strengthen(broken, SMALL, GRID, capture=True)
        self.assertEqual(report["status"], "baseline-failed")
        self.assertEqual(report["searches"], [])
        self.assertNotIn("suite", report)
        for budget in (117, 118, 227, 5733):
            with self.subTest(budget=budget):
                partial = c.strengthen(AWARD, SMALL, GRID, capture=True, total_limit=budget)
                self.assertEqual(partial["summary"]["steps"], budget)
                self.assertEqual(partial["status"], "inconclusive")
                self.assertNotIn("suite", partial)
        full = c.strengthen(AWARD, SMALL, GRID, capture=True, total_limit=5734)
        self.assertEqual(full["status"], "complete")
        restricted = c.strengthen(AWARD, SMALL, GRID, capture=True, max_mutants=1)
        self.assertEqual(restricted["searches"], [])
        self.assertNotIn("suite", restricted)
        self.assertEqual(restricted["status"], "inconclusive")

    def test_survivor_search_respects_a_print_cap(self):
        text = "input n; if n > 0 { print n; }"
        start = suite({"name": "negative", "inputs": {"n": -1}, "output": []})
        outcome = c.strengthen(text, start, {"n": (-1, 1)}, output_limit=0, capture=True)
        self.assertEqual(outcome["status"], "inconclusive")
        self.assertNotIn("suite", outcome)
        self.assertEqual(outcome["searches"][0]["reason"], "output limit")
        self.assertEqual(outcome["searches"][0]["side"], "right")

    def test_checked_even_when_nothing_would_be_added(self):
        source = "print 1;"
        original = suite({"name": "one", "output": [1]})
        with self.assertRaises(ValueError):
            c.strengthen(source, original, {"x": (0, 1)})
        for invalid in (None, 0, 1):
            with self.assertRaises(TypeError):
                c.strengthen(source, original, {}, capture=invalid)
        full = suite(*({"name": f"n{i}", "inputs": {"n": 1}, "output": [1]}
                       for i in range(256)))
        with self.assertRaisesRegex(c.ChalkError, "combined suite exceeds 256 cases"):
            c.strengthen("input n; print n>0;", full, {"n": (0, 1)}, capture=True)

    def test_cli_safe_writes_and_readback(self):
        def cli(*args, status=0):
            run = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *map(str, args)],
                                 cwd=ROOT, capture_output=True, text=True, timeout=25, input="")
            self.assertEqual(run.returncode, status, run.stdout + run.stderr)
            self.assertNotIn("Traceback", run.stderr)
            return run.stdout
        path = "examples/award.chalk"
        search = ("strengthen", path, "examples/award_small.tests.json",
                  "--range", "score=0..100", "--range", "completed=0..1")
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "expanded cases.json"
            cli(*search, "--total-limit", 5733, "-o", out, status=3)
            self.assertFalse(out.exists())
            hit = json.loads(cli(*search, "--strict", "-o", out, "--json"))
            self.assertEqual(hit["saved_suite"], str(out))
            self.assertNotIn("suite", hit)
            original = out.read_bytes()
            cli(*search, "-o", out, status=2)
            self.assertEqual(out.read_bytes(), original)
            self.assertIn("4/4 passed", cli("test", path, out))
            self.assertIn("Detected 2", cli("mutate", path, out, "--strict"))
        skipped = cli("strengthen", path, "examples/award_small.tests.json", "--strict",
                      "--range", "score=76", "--range", "completed=1", status=3)
        self.assertIn("agrees on 1 pair", skipped)
        cli("strengthen", "-", "-", status=2)
