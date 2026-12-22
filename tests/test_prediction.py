"""Read-only single-step forecasts and the learner-facing prompts they power."""
from dataclasses import FrozenInstanceError
from io import StringIO
from pathlib import Path
import subprocess
import sys
import unittest

import chalkstep as c
from chalkstep.debugger import debug_session


ROOT = Path(__file__).resolve().parents[1]


def machine(text, **kwargs):
    return c.Machine(c.assemble(text), **kwargs)


class PredictionTests(unittest.TestCase):
    def test_questions_cover_writes_arithmetic_control_and_halt(self):
        vm = machine(".slot p\nPUSH 7\nSTORE 0\nLOAD 0\nPUSH 2\nDIV\nPRINT\nPUSH 1\n"
                     "ASSERT\nCLEAR 0\nPUSH 0\nJZ end\nJUMP end\nend:\nHALT", history=2)
        expected = ["7", "7", "7", "2", "3", "3", "1", "ok", "unset", "0", "12", "halt"]
        for i, word in enumerate(expected, 1):
            snapshot = c.save_session(vm)
            event = vm.preview()
            question = c.question(vm)
            self.assertIsInstance(question, c.Question)
            self.assertTrue(question.check(word), question)
            self.assertEqual(question.step, i)
            self.assertEqual(question.pc, vm.pc)
            self.assertEqual(question.before, vm.stack)
            self.assertIn(vm.instruction.op, question.prompt)
            self.assertIn(f"pc={vm.pc}", question.explanation)
            self.assertEqual(c.save_session(vm), snapshot)
            self.assertEqual(vm.step(), event)
        self.assertEqual(vm.output, (3,))
        self.assertEqual(vm.spent, 12)
        self.assertIsNone(vm.preview())
        with self.assertRaisesRegex(ValueError, "already halted"):
            c.question(vm)

    def test_case_inspection_and_invalid_answers_are_non_executing(self):
        vm = machine("PUSH 0\nPRINT\nHALT")
        question = c.question(vm)
        with self.assertRaises(FrozenInstanceError):
            question.answer = "4"
        for accepted in ("+0", "-0", " 0 ", "0000"):
            self.assertTrue(question.check(accepted))
        for other in ("ok", "unset", "halt", "fault", "limit", "9"):
            self.assertFalse(question.check(other))
        for invalid in ("1+1", "3 4", "0x1", "9" * 500, 1, False, "", "１",
                        "-9223372036854775809", "9223372036854775808"):
            with self.assertRaises(ValueError):
                question.check(invalid)
        self.assertEqual((vm.steps, vm.spent, vm.output), (0, 0, ()))
        vm.step()
        self.assertTrue(c.question(vm).check("0"))
        self.assertIn("print 0", c.question(vm).explanation)
        self.assertEqual(vm.output, ())

    def test_errors_are_forecast_without_consuming_or_hiding_the_failure(self):
        plans = [
            (machine("PUSH 0\nASSERT\nHALT"), "fault", "assertion failed", 1),
            (machine("PUSH 2\nPUSH 0\nDIV\nPRINT\nHALT"), "fault", "division by zero", 2),
            (machine("PUSH 5\nPRINT\nHALT", limit=1, output_limit=0),
             "limit", "instruction limit 1 reached", 1),
            (machine("PUSH 5\nPRINT\nPUSH 7\nPRINT\nHALT", output_limit=1),
             "limit", "output limit 1 reached", 3),
        ]
        for vm, answer, detail, steps in plans:
            for _ in range(steps):
                vm.step()
            snapshot = c.save_session(vm)
            test = c.question(vm)
            self.assertEqual(test.answer, answer)
            self.assertIn(detail, test.explanation)
            self.assertEqual(c.save_session(vm), snapshot)
            with self.assertRaisesRegex(c.ChalkError, detail):
                vm.step()
            self.assertEqual(c.save_session(vm), snapshot)

    def test_debugger_can_forecast_a_fault_and_still_quit_normally(self):
        vm = machine("PUSH 0\nASSERT\nHALT")
        err = StringIO()
        result = debug_session(vm, StringIO("step\npreview\npredict fault\npredict 1+2\nquit\n"),
                               StringIO(), err)
        self.assertEqual(result, 0)
        self.assertIn("assertion failed", err.getvalue())
        self.assertIn("Correct.", err.getvalue())
        self.assertIn("signed 64-bit integer", err.getvalue())
        self.assertEqual(debug_session(vm, StringIO("step\npreview\nquit\n"), StringIO(), err), 1)
        self.assertEqual(vm.spent, 1)

    def test_watch_and_condition_pause_state_is_stable(self):
        vm = c.Machine(c.compile_source("input n;\nprint n;"), inputs={"n": -2}, history=1)
        vm.watch("n")
        vm.add_breakpoint(2, condition="n / 0")
        self.assertEqual(vm.resume(), "watchpoint")
        self.assertEqual(vm.last_watch.new, -2)
        mark = vm.last_watch
        self.assertEqual(c.question(vm).answer, "3")
        self.assertIs(vm.last_watch, mark)
        self.assertEqual(vm.resume(), "condition-error")
        diagnostic = vm.last_condition_error
        self.assertIsNotNone(diagnostic)
        self.assertEqual(c.question(vm).answer, "3")
        self.assertIs(vm.last_condition_error, diagnostic)
        self.assertEqual(vm.resume(), "halt")
        self.assertEqual(vm.output, (-2,))

    def test_console_script_and_true_cli_process(self):
        script = (ROOT / "examples/predict.txt").read_text(encoding="utf-8")
        result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "debug", "examples/gcd.chalk"],
                                cwd=ROOT, input=script, text=True, capture_output=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "21\n")
        self.assertEqual(result.stderr.count("Correct."), 3)
        self.assertIn("Try again", result.stderr)
        self.assertIn("nonzero fallthrough  next pc=11", result.stderr)
        self.assertIn("stack=[1071, 462] -> [147]", result.stderr)
        self.assertIn("remainder[2] unset -> 147", result.stderr)
        self.assertIn("steps=74  spent=74", result.stderr)
