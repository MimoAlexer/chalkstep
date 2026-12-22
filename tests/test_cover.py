"""Bounded search, greedy selection and end-to-end generation of lesson inputs."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chalkstep import Machine, compare_programs, compile_source, cover_inputs, record_suite, run_suite

ROOT = Path(__file__).resolve().parents[1]
GOOD = "examples/award.chalk"
BUGGY = "examples/buggy_award.chalk"
DOMAINS = {"score": (0, 100), "completed": (0, 1)}


def code(path):
    return compile_source((ROOT / path).read_text(encoding="utf-8"))


class CoverTests(unittest.TestCase):
    def test_full_coverage_can_still_miss_the_boundary(self):
        award, buggy = code(GOOD), code(BUGGY)
        for program, threshold, cost in ((award, 75, 3714), (buggy, 76, 3711)):
            report = cover_inputs(program, DOMAINS)
            self.assertEqual(report["rows"], [{"completed": 1, "score": threshold},
                                              {"completed": 0, "score": 0}])
            self.assertEqual(report["search"]["steps"], cost)
            self.assertEqual(report["search"]["completed"], 202)
            self.assertEqual(report["search"]["distinct"], 3)
            self.assertEqual(report["summary"]["steps"], 39)
            self.assertEqual(report["missing"], [])
            tests = record_suite(award, report["rows"])
            graded = run_suite(buggy, tests)
            self.assertEqual(graded["coverage"]["complete"], threshold == 76)
            self.assertEqual(graded["summary"]["failed"], int(threshold == 75))
        witness = compare_programs(award, buggy, DOMAINS)
        self.assertEqual(witness["inputs"]["score"], 75)

    def test_row_cap_and_unobserved_are_separate(self):
        program = code(GOOD)
        one = cover_inputs(program, DOMAINS, max_cases=1)
        self.assertEqual(len(one["rows"]), 1)
        self.assertEqual([miss["pc"] for miss in one["missing"]], [9, 16])
        self.assertEqual({miss["reason"] for miss in one["missing"]}, {"case limit"})
        restricted = cover_inputs(program, DOMAINS | {"score": (0, 74)})
        self.assertEqual([(miss["pc"], miss["reason"]) for miss in restricted["missing"]],
                         [(16, "unobserved"), (17, "unobserved")])

    def test_partial_run_never_credited_even_when_it_reaches_all_statements(self):
        source = compile_source("print 1;")
        cost = Machine(source).run().steps
        self.assertTrue(cover_inputs(source, {}, total_limit=cost)["summary"]["complete"])
        partial = cover_inputs(source, {}, total_limit=cost - 1)
        self.assertEqual(partial["search"]["limited"], 1)
        self.assertEqual(partial["summary"]["statements_covered"], 0)
        self.assertEqual(partial["rows"], [])
        exhausted = cover_inputs(code(GOOD), DOMAINS, total_limit=37)
        self.assertEqual(exhausted["search"], {
            "cases": 202, "attempted": 3, "completed": 2, "faults": 0, "limited": 1,
            "skipped": 199, "steps": 37, "distinct": 1, "max_cases": 256,
        })
        self.assertFalse(exhausted["summary"]["complete"])

    def test_search_recovers_after_runtime_and_per_run_limits(self):
        program = compile_source("input n; if n==0 { assert 0; } if n==1 { while 1 {} } print n;")
        result = cover_inputs(program, {"n": (-1, 1)}, limit=45)
        self.assertEqual(result["rows"], [{"n": -1}])
        self.assertEqual(result["search"]["faults"], 1)
        self.assertEqual(result["search"]["limited"], 1)
        self.assertEqual(result["search"]["completed"], 1)
        self.assertEqual(result["search"]["attempted"], 3)
        self.assertEqual(result["search"]["skipped"], 0)

    def test_cap_signed_endpoints_and_query_validation(self):
        program = compile_source("input n; print n;")
        minimum = -(1 << 63)
        maximum = (1 << 63) - 1
        self.assertEqual(cover_inputs(program, {"n": (minimum, minimum+3)})["rows"],
                         [{"n": minimum+3}])
        near = cover_inputs(program, {"n": (maximum-4095, maximum)})
        self.assertEqual(near["search"]["completed"], 4096)
        self.assertEqual(near["rows"], [{"n": maximum - 4095}])
        for bad in ({}, {"n": (minimum, maximum)}, {"n": (4, 3)}, {"n": (True, 1)}):
            with self.assertRaises(ValueError):
                cover_inputs(program, bad)
        for key in ("limit", "total_limit", "max_cases"):
            for value in (False, -1, 0, 1.1):
                with self.assertRaises(ValueError):
                    cover_inputs(program, {"n": (0, 1)}, **{key: value})
        with self.assertRaises(ValueError):
            cover_inputs(program, {"n": (0, 1)}, max_cases=257)

    def test_saved_rows_feed_cli_profile_and_record(self):
        def cli(*args, status=0, data=""):
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *map(str, args)],
                                    cwd=ROOT, input=data, text=True, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, status, (result.stdout, result.stderr))
            self.assertNotIn("Traceback", result.stderr)
            return result.stdout
        flags = ["--range", "score=0..100", "--range", "completed=0..1"]
        with tempfile.TemporaryDirectory() as folder:
            rows = Path(folder) / "picked rows.jsonl"
            saved = Path(folder) / "award.chb"
            raw = cli("cover", BUGGY, *flags, "-o", rows, "--json")
            report = json.loads(raw)
            before = rows.read_bytes()
            self.assertEqual([json.loads(x) for x in before.splitlines()], report["rows"])
            cli("cover", GOOD, *flags, "--optimize", "-o", rows, status=2)
            self.assertEqual(rows.read_bytes(), before)
            cli("compile", BUGGY, "-o", saved)
            self.assertEqual(cli("cover", saved, *flags, "--bytecode", "--json"), raw)
            cli("profile", BUGGY, "--cases", rows, "--require-complete")
            recorded = cli("record", GOOD, rows)
            cli("test", BUGGY, "-", "--require-complete", data=recorded)
            partial = cli("cover", GOOD, *flags, "--max-cases", "1", status=3)
            self.assertIn("case limit", partial)
            missing = Path(folder) / "none.jsonl"
            cli("cover", "-", "-o", missing, data="assert 0;", status=3)
            self.assertFalse(missing.exists())
        cli("cover", BUGGY, *flags, "--range", "completed=1", status=2)
