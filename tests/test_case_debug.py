"""Incremental checking, error budgets and stop priority."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chalkstep import (
    Case, ChalkError, Machine, assess, compile_source, load_cases, match_case, run_suite,
    save_session, workbook,
)


class CaseTests(unittest.TestCase):
    def test_one_output_at_a_time_with_breaks_watches_and_back(self):
        vm = Machine(compile_source("let n=2;\nwhile n {\n n=n-1;\n print n;\n}\n"), history=128)
        self.assertIsNone(vm.last_output)
        vm.add_breakpoint(4)
        vm.watch("n")
        self.assertEqual([vm.run_to_output() for _ in range(4)],
                         ["watchpoint", "watchpoint", "breakpoint", "output"])
        self.assertEqual(vm.last_output, 1)
        self.assertEqual([vm.run_to_output() for _ in range(3)],
                         ["watchpoint", "breakpoint", "output"])
        self.assertEqual(vm.last_output, 0)
        vm.back()
        self.assertEqual(vm.last_output, 1)
        self.assertEqual(vm.run_to_output(), "output")
        self.assertEqual(vm.output, (1, 0))
        self.assertEqual(vm.run_to_output(), "halt")
        self.assertEqual(vm.run_to_output(), "halt")

    def test_first_wrong_value_stops_before_fault_without_repeating_work(self):
        vm = Machine(compile_source("print 1; print 2; assert 0;"), history=50)
        case = Case("two", {}, (1, 9), {}, None)
        self.assertEqual(match_case(vm, case), "mismatch")
        self.assertEqual(vm.instruction.op, "MARK")
        seen = vm.steps
        self.assertEqual(match_case(vm, case), "mismatch")
        self.assertEqual(vm.steps, seen)
        self.assertEqual(assess(case, vm).detail, "output[1]  expected 9, got 2")
        vm.back()
        self.assertEqual(assess(case, vm).status, "pending")
        self.assertEqual(vm.stack, (2,))
        self.assertEqual(match_case(vm, case), "mismatch")

    def test_expected_fault_and_inconclusive_limit_after_undo(self):
        vm = Machine(compile_source("while 1 {}"), limit=10, history=10)
        case = Case("timeout", {}, None, {}, {"phase": "limit"})
        with self.assertRaises(ChalkError) as failed:
            match_case(vm, case)
        self.assertEqual(assess(case, vm, failed.exception).status, "pass")
        vm.back()
        self.assertEqual(assess(case, vm).status, "pending")
        with self.assertRaises(ChalkError) as second:
            match_case(vm, case)
        self.assertEqual(assess(case, vm, second.exception).status, "inconclusive")
        self.assertEqual(assess(case, vm, second.exception).exit_code, 3)

    def test_wrong_output_stays_wrong_if_replay_uses_up_the_budget(self):
        vm = Machine(compile_source("print 4; print 8; while 1 {}"), limit=7, history=7)
        case = Case("wrong", {}, (4, 701), {}, None)
        self.assertEqual(match_case(vm, case), "mismatch")
        vm.back()
        with self.assertRaises(ChalkError) as failed:
            vm.resume()
        self.assertEqual(vm.output, (4, 8))
        self.assertEqual(assess(case, vm, failed.exception).status, "fail")

    def test_condition_error_is_recoverable_not_a_case_fault(self):
        vm = Machine(compile_source("input n;\nprint n;"), inputs={"n": 0})
        vm.add_breakpoint(2, condition="5 / n")
        case = Case("zero", {"n": 0}, (0,), {}, None)
        self.assertEqual(match_case(vm, case), "condition-error")
        self.assertEqual(assess(case, vm).status, "pending")
        self.assertEqual(match_case(vm, case), "halt")
        self.assertEqual(assess(case, vm).status, "pass")

    def test_workbook_grading_matches_all_solutions_and_starters(self):
        for lesson in workbook():
            for source in [lesson.starter, lesson.solution]:
                program = compile_source(source)
                rows = run_suite(program, lesson.suite)["cases"]
                for case, expected in zip(load_cases(lesson.suite), rows, strict=True):
                    with self.subTest(exercise=lesson.id, case=case.name):
                        vm = Machine(program, inputs=case.inputs)
                        fault = None
                        try:
                            match_case(vm, case)
                        except ChalkError as exc:
                            fault = exc
                        self.assertEqual(assess(case, vm, fault).status, expected["status"])
                        self.assertLessEqual(vm.steps, expected["steps"])

    def test_input_mismatch_detected_before_advancing(self):
        vm = Machine(compile_source("input n; print n;"), inputs={"n": 4})
        case = Case("different", {"n": 5}, (5,), {}, None)
        with self.assertRaises(ValueError):
            match_case(vm, case)
        with self.assertRaises(ValueError):
            assess(case, vm)
        self.assertEqual(vm.steps, 0)

    def test_selector_errors_and_incompatible_resume(self):
        def cli(*args, code=2):
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *map(str, args)],
                                    text=True, input="match\n", capture_output=True, timeout=15)
            self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(result.stdout, "")
            return result.stderr

        base = ("debug", "examples/award.chalk")
        file = ("--suite", "examples/award.tests.json")
        rejected = cli(*base, *file, "--case", "missing completion", code=0)
        self.assertIn("PASS  missing completion  expected input error", rejected)
        self.assertNotIn("entry  pc=", rejected)
        cli(*base, "--case", "threshold")
        cli(*base, "--suite", "-")
        cli(*base, *file)
        cli(*base, *file, "--case", "Threshold")
        cli(*base, *file, "--lesson", "clock")
        cli(*base, *file, "--case", "threshold", "--input", "score=75")
        with tempfile.TemporaryDirectory() as folder:
            suite = Path(folder)/"one.json"
            session = Path(folder)/"different.chs"
            suite.write_text('{"format":"chalkstep-tests/1","cases":[]}', encoding="utf-8")
            self.assertIn(str(suite), cli(*base, "--suite", suite, code=1))
            session.write_text(save_session(Machine(compile_source("print 1;"))), encoding="utf-8")
            error = cli("resume", session, *file, "--case", "threshold")
            self.assertIn("inputs do not match", error)
