"""Distinguish useful starter mismatches, missing keys and incomplete evidence."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
import unittest

import chalkstep as c


ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "examples/workshop.course.json"
WORKSHOP = c.load_course(FILE.read_text(encoding="utf-8"))
DOUBLE = WORKSHOP[0]


def exercise(starter, solution, *cases):
    suite = json.dumps({"format": "chalkstep-tests/2", "cases": [
        {"name": f"sample {i}", **row} for i, row in enumerate(cases, 1)
    ]})
    return c.Lesson("sample", "Example", "Produce the answer.", ("First", "Next"),
                    starter, solution, suite)


def inspect(item, **options):
    return c.check_course([item], **options)["lessons"][0]


class CourseCheckTests(unittest.TestCase):
    def test_entire_workbook_and_last_fault_at_boundary(self):
        complete = c.check_course(total_limit=123213)
        self.assertEqual(complete["status"], "verified")
        self.assertEqual(complete["summary"], {
            "lessons": 12, "cases": 130, "starter_mismatches": 53,
            "solution_passes": 130, "steps": 123212, "remaining": 1, "verified": 12,
            "failed": 0, "unverified": 0, "inconclusive": 0,
        })
        mean = next(row for row in complete["lessons"] if row["id"] == "average")
        self.assertEqual(mean["starter"]["mismatches"], 3)
        self.assertEqual(mean["starter"]["first"]["difference"]["actual"]["phase"], "runtime")
        short = c.check_course(total_limit=123212)
        self.assertEqual(short["summary"]["steps"], 123212)
        self.assertEqual(short["summary"]["inconclusive"], 1)
        last = short["lessons"][-1]
        self.assertEqual((last["id"], last["solution"]["interrupted"]), ("table", "Cap too high"))

    def test_staff_copy_student_copy_and_empty_solution(self):
        report = c.check_course(WORKSHOP)
        self.assertEqual(report["summary"]["steps"], 144)
        self.assertEqual(report["summary"]["verified"], 2)
        learner = c.load_course(c.dump_course(WORKSHOP, include_solutions=False))
        report = c.check_course(learner)
        self.assertEqual(report["status"], "unverified")
        self.assertEqual(report["summary"]["steps"], 42)
        self.assertEqual(report["summary"]["solution_passes"], 0)
        self.assertEqual(report["lessons"][0]["solution"]["status"], "missing")
        blank = inspect(exercise("print 1;", "", {"output": []}))
        self.assertEqual((blank["status"], blank["steps"]), ("verified", 5))

    def test_successful_last_halt_at_exact_limit(self):
        self.assertEqual(inspect(DOUBLE, total_limit=28)["status"], "verified")
        for budget in (1, 11, 12, 13, 27):
            trial = inspect(DOUBLE, total_limit=budget)
            self.assertEqual(trial["status"], "inconclusive")
            self.assertEqual(trial["steps"], budget)
        report = c.check_course(WORKSHOP, total_limit=28)
        self.assertEqual(report["lessons"][0]["status"], "verified")
        trailing = report["lessons"][1]
        self.assertEqual(trailing["status"], "inconclusive")
        self.assertEqual(trailing["steps"], 0)
        self.assertEqual(trailing["solution"]["skipped"], 5)

    def test_input_errors_are_checked_but_do_not_count_as_learning_gaps(self):
        missing = {"inputs": {}, "error": {"phase": "input", "message": "missing input 'x'",
                                             "line": 1, "column": 7}}
        extra = {"inputs": {"x": 2, "y": 1}, "error": {"phase": "input",
                 "message": "unexpected input 'y'", "line": 1, "column": 1}}
        normal = {"inputs": {"x": 2}, "output": [3]}
        start, end = "input x; print x;", "input x; print x + 1;"
        task = exercise(start, end, missing, extra, normal)
        exact = inspect(task, total_limit=14)
        self.assertEqual((exact["status"], exact["starter"]["mismatches"],
                          exact["solution"]["passed"]), ("verified", 1, 3))
        self.assertEqual(inspect(task, total_limit=13)["status"], "inconclusive")
        later = inspect(exercise(start, end, normal, missing), total_limit=14)
        self.assertEqual(later["status"], "inconclusive")
        self.assertEqual(later["solution"]["skipped"], 1)
        wrong = inspect(exercise(start, end, missing | {"error": {"phase": "input", "column": 4}},
                                 normal))
        self.assertEqual(wrong["status"], "failed")
        self.assertEqual(wrong["starter"]["input_mismatches"], 1)
        self.assertEqual(wrong["starter"]["mismatches"], 1)
        for broken in (
            exercise(start, end, missing, extra),
            exercise(start, "input y; print y;", normal),
            exercise(start, None, {"inputs": {"y": 2}, "output": [2]}),
            exercise(start, None, normal, {"inputs": {"x": 2}, "error": {"phase": "input"}}),
        ):
            invalid = inspect(broken)
            self.assertEqual((invalid["status"], invalid["steps"]), ("failed", 0))
            self.assertTrue(invalid["issues"])

    def test_reject_ineffective_starter_or_incorrect_solution(self):
        unchanged = inspect(replace(DOUBLE, starter=DOUBLE.solution))
        self.assertEqual(unchanged["status"], "failed")
        self.assertIn("already satisfies", unchanged["starter"]["reason"])
        polluted = inspect(replace(DOUBLE, solution="input x; let y=x+x; print y;"))
        self.assertEqual(polluted["status"], "failed")
        self.assertEqual(polluted["solution"]["first"]["difference"]["field"], "globals.y")
        invalid = inspect(replace(DOUBLE, starter="\nprint missing;"))
        self.assertEqual(invalid["status"], "failed")
        self.assertEqual((invalid["starter"]["error"]["line"], invalid["steps"]), (2, 0))

    def test_no_credit_for_interruption_or_missing_answers(self):
        slow = inspect(replace(DOUBLE, starter="input x; while 1 {}"), limit=20)
        self.assertEqual((slow["status"], slow["starter"]["limited"]), ("inconclusive", 2))
        self.assertEqual(slow["starter"]["mismatches"], 0)
        blocked = inspect(DOUBLE, output_limit=0)
        self.assertEqual(blocked["status"], "inconclusive")
        self.assertEqual(blocked["starter"]["mismatches"], 0)
        self.assertEqual(blocked["solution"]["limited"], 2)
        intentional = exercise("input x; if x { while 1 {} } print 0;",
                               "input x; if x { while 1 {} } print 1;",
                               {"inputs": {"x": 0}, "output": [1]},
                               {"inputs": {"x": 1}, "error": {"phase": "limit"}})
        self.assertEqual(inspect(intentional, limit=30)["status"], "inconclusive")

    def test_expected_runtime_fault_requires_a_spare_attempt(self):
        task = exercise("input x; print 0;", "input x; print 5/x;",
                        {"inputs": {"x": 1}, "output": [5]},
                        {"inputs": {"x": 0}, "error": {"phase": "runtime"}})
        report = inspect(task)
        self.assertEqual((report["status"], report["steps"]), ("verified", 25))
        self.assertEqual(inspect(task, total_limit=25)["status"], "inconclusive")
        self.assertEqual(inspect(task, total_limit=26)["status"], "verified")

    def test_learn_cli_modes(self):
        def learn(*args, stdin="", status=0):
            proc = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "learn", "--course",
                                   str(FILE), *map(str, args)], cwd=ROOT, text=True, input=stdin,
                                  capture_output=True, timeout=30)
            self.assertEqual(proc.returncode, status, proc.stdout + proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            return proc.stdout
        self.assertIn("Verified 2/2", learn("--self-check"))
        report = learn("double", "--self-check", "--json", "--total-limit", 28)
        self.assertEqual(json.loads(report), c.check_course([DOUBLE], total_limit=28))
        learn("--self-check", "--output-limit", 0, status=3)
        learn("double", "--check", "-", "--total-limit", 16, stdin=DOUBLE.solution)
        learn("double", "--check", "-", "--total-limit", 15, stdin=DOUBLE.solution, status=1)
        learn("--self-check", "--case", "One", status=2)
        learn("--self-check", "--export", "-", status=2)
        learn("--limit", "5", status=2)
