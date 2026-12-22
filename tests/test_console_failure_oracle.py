"""Failure snapshots describe the attempted command, never committed REPL state."""

from pathlib import Path
import subprocess
import sys
import unittest

import chalkstep as c


ROOT = Path(c.__file__).resolve().parent.parent
STAGED = "  x = 99; print x; print 2 + 3; print 7 / 0;  "


def committed(shell):
    return shell.count, shell.source, shell.variables


class ConsoleFailureOracle(unittest.TestCase):
    def fail_entry(self, shell, raw, phase):
        before = committed(shell)
        budget = shell.remaining
        with self.assertRaises(c.ChalkError) as caught:
            shell.submit(raw)
        error = caught.exception
        failure = shell.last_failure
        self.assertEqual(phase, error.phase)
        self.assertEqual((raw, error.phase, error.message, error.span),
                         (failure.source, failure.phase, failure.message, failure.span))
        cost = 0 if failure.step is None else failure.step - 1
        view = failure.render()
        self.assertIsInstance(view, str)
        self.assertEqual(view, failure.render())
        self.assertEqual(before, committed(shell))
        self.assertEqual(budget - cost, shell.remaining)
        return failure

    def details(self, failure, step, pc, op, stack, discarded):
        self.assertEqual((step, pc, op, stack, discarded),
                         (failure.step, failure.pc, failure.op, failure.stack,
                          failure.discarded_outputs))

    def test_rollback_lifetime_and_read_only_snapshot(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                shell = c.Console(optimize=optimized)
                self.assertIsNone(shell.last_failure)
                shell.submit("let x = 5;")
                self.assertIsNone(shell.last_failure)
                fault = self.fail_entry(shell, STAGED, "runtime")
                # The synthetic input prefix contributes two instructions.
                # Folding 2 + 3 removes two more from the failed command.
                pc = 14 if optimized else 16
                self.details(fault, pc + 1, pc, "DIV", (7, 0), 2)
                self.assertEqual(c.Span(STAGED.index("/"), STAGED.index("/") + 1), fault.span)
                with self.assertRaises((AttributeError, TypeError)):
                    fault.pc = 0
                old_view = fault.render()
                self.assertEqual((5,), shell.submit("print x;").output)
                self.assertEqual(fault, shell.last_failure)
                shell.undo()
                self.assertEqual(fault, shell.last_failure)
                for raw, phase in (("print x; let y = ;", "parse"),
                                   ("print x; print missing;", "resolve")):
                    rejected = self.fail_entry(shell, raw, phase)
                    self.details(rejected, None, None, None, (), 0)
                self.assertEqual(old_view, fault.render())
                shell.reset()
                self.assertIsNone(shell.last_failure)

    def test_saved_definition_keeps_the_callers_waiting_operand(self):
        for optimized in (False, True):
            shell = c.Console(optimize=optimized)
            shell.submit("fn div(a, b) = a / b;")
            failure = self.fail_entry(shell, "print 11; print 2 + div(7, 0);", "runtime")
            self.details(failure, 13, 12, "DIV", (2, 7, 0), 1)
            self.assertIn("saved definition", failure.message)
            self.assertEqual((3,), shell.submit("div(9, 3)").output)
            self.assertEqual(failure, shell.last_failure)

    def test_limits_identify_the_uncommitted_opcode(self):
        limited = self.fail_entry(c.Console(limit=14),
                                  "let i=2; while i { i = i - 1; }", "limit")
        self.details(limited, 15, 5, "JZ", (1,), 0)
        capped = self.fail_entry(c.Console(output_limit=1), "print 11; print 12;", "limit")
        self.details(capped, 6, 5, "PRINT", (12,), 1)

    def test_last_uses_stderr_and_never_replays_discarded_prints(self):
        raw = "x = 99; print x; print 7 / 0;"
        shell = c.Console()
        shell.submit("let x = 5;")
        view = self.fail_entry(shell, raw, "runtime").render().strip()
        self.assertIn("DIV", view)
        self.assertIn("stack=[7, 0]", view)
        script = f"let x = 5;\n{raw}\n:last\nprint x;\n:undo\n:last\n:quit\n"
        proc = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "repl"],
                              cwd=ROOT, input=script, text=True, capture_output=True, timeout=10)
        self.assertEqual(1, proc.returncode)
        self.assertEqual(["5"], proc.stdout.splitlines())
        self.assertGreaterEqual(proc.stderr.count(view), 2, proc.stderr)
