"""Every practice challenge must be solvable and independently checkable."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chalkstep import (
    ChalkError, compile_source, interpret, lesson, load_cases, run_suite, workbook,
)

ROOT = Path(__file__).resolve().parents[1]


class WorkbookTests(unittest.TestCase):
    def test_solutions_cover_all_cases_and_starters_need_work(self):
        items = workbook()
        self.assertEqual(len({item.id for item in items}), 12)
        total = 0
        for item in items:
            self.assertEqual(len(item.hints), 2)
            self.assertEqual(lesson(item.id), item)
            cases = load_cases(item.suite)
            total += len(cases)
            with self.subTest(lesson=item.id):
                starter = run_suite(compile_source(item.starter), item.suite)
                self.assertGreater(starter["summary"]["failed"], 0)
                for optimize in (True, False):
                    solved = compile_source(item.solution, optimize=optimize)
                    report = run_suite(solved, item.suite)
                    self.assertEqual(report["summary"]["passed"], len(cases), report)
                for case in cases:
                    if case.error:
                        with self.assertRaises(ChalkError) as expected:
                            interpret(item.solution, inputs=case.inputs)
                        self.assertEqual(case.error["phase"], expected.exception.phase)
                        self.assertEqual(case.error["message"], expected.exception.message)
                    else:
                        result = interpret(item.solution, inputs=case.inputs)
                        self.assertEqual(result.output, case.output)
        self.assertEqual(total, 130)
        with self.assertRaises(ValueError):
            lesson("../examples")

    def test_select_case_without_revealing_answers(self):
        def learn(*args, src="", status=0):
            proc = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "learn", *args],
                                  cwd=ROOT, input=src, text=True, timeout=20, capture_output=True)
            self.assertEqual(proc.returncode, status, (proc.stderr, proc.stdout))
            self.assertNotIn("Traceback", proc.stderr)
            return proc.stdout
        text = learn("packs", "--list-cases")
        self.assertIn("Two sevens  items=14", text)
        report = json.loads(learn("table", "--list-cases", "--json"))
        self.assertEqual(report["exercise"], "table")
        self.assertEqual(len(report["cases"]), 13)
        self.assertTrue(all(set(row) == {"name", "inputs"} for row in report["cases"]))
        check = ["multiples", "--check", "-", "--case", "First overlap", "--json"]
        failed = json.loads(learn(*check, src=lesson("multiples").starter, status=1))
        self.assertEqual(failed["summary"]["total"], 1)
        self.assertEqual(failed["cases"][0]["difference"],
                         {"field": "output[0]", "expected": 60, "actual": 75})
        passed = json.loads(learn(*check, src=lesson("multiples").solution))
        self.assertEqual(passed["summary"]["passed"], 1)
        missing = json.loads(learn("packs", "--check", "-", "--case", "unknown", "--json",
                                   src=lesson("packs").solution, status=1))
        self.assertEqual(missing["error"]["phase"], "suite")
        self.assertEqual(missing["error"]["name"], "<workbook>")
        learn("leap", "--case", "First year", status=2)
        learn("leap", "--check", "-", "--list-cases", status=2)
        learn("--list-cases", status=2)

    def test_cli_workflow(self):
        def cli(*args, stdin="", status=0):
            proc = subprocess.run([sys.executable, "-m", "chalkstep", "learn", *map(str, args)],
                                  cwd=ROOT, input=stdin, text=True, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, status, (proc.stdout, proc.stderr))
            self.assertNotIn("Traceback", proc.stderr)
            return proc.stdout
        self.assertIn("average", cli())
        self.assertIn(lesson("average").prompt, cli("average"))
        self.assertIn(lesson("average").hints[1], cli("average", "--hint", 2))
        self.assertEqual(cli("average", "--starter"), lesson("average").starter)
        self.assertEqual(load_cases(cli("average", "--cases")), load_cases(lesson("average").suite))
        with tempfile.TemporaryDirectory() as folder:
            draft = Path(folder) / "answer.chalk"
            cli("average", "--init", draft)
            self.assertEqual(draft.read_text(encoding="utf-8"), lesson("average").starter)
            cli("average", "--init", draft, status=2)
            cli("average", "--check", draft, status=1)
        answer = cli("average", "--solution")
        report = cli("average", "--check", "-", "--json", stdin=answer)
        self.assertEqual(json.loads(report)["summary"]["passed"], 10)
        for source, phase in (("input seconds; print 0", "parse"),
                              ("print missing;", "resolve"), ("@", "lex")):
            failure = cli("clock", "--check", "-", "--json", stdin=source, status=1)
            details = json.loads(failure)["error"]
            self.assertEqual((details["phase"], details["line"]), (phase, 1))
            self.assertEqual(details["name"], "<stdin>")
            self.assertIn("column", details)
        failed = cli("clock", "--check", "-", stdin=lesson("clock").starter, status=1)
        self.assertIn("Reproduce with --input seconds=", failed)
        cli("unknown", status=2)
        cli("--solution", status=2)
        cli("digits", "--json", status=2)
