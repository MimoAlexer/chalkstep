"""Inspect a rejected submission without replay or changes to committed state."""
from dataclasses import FrozenInstanceError
from io import StringIO
from pathlib import Path
import unittest

import chalkstep as c
from chalkstep.console import repl


class Postmortem(unittest.TestCase):
    def reject(self, shell, raw):
        with self.assertRaises(c.ChalkError) as cm:
            shell.submit(raw)
        result = shell.last_failure
        self.assertIsInstance(result, c.ConsoleFailure)
        self.assertEqual((result.phase, result.span, result.message),
                         (cm.exception.phase, cm.exception.span, cm.exception.message))
        return result

    def test_staged_updates_and_prints_are_rolled_back(self):
        shell = c.Console()
        self.assertIsNone(shell.last_failure)
        shell.submit("const v=7; let x=0;")
        raw = "print 999; x=8; print v / (8-x);"
        error = self.reject(shell, raw)
        self.assertEqual(error.span.start, raw.index("/"))
        self.assertEqual((error.stack, error.op, error.discarded_outputs), ((7, 0), "DIV", 1))
        self.assertEqual(shell.variables, {"v": 7, "x": 0})
        self.assertEqual(shell.constants, frozenset({"v"}))
        self.assertNotIn("999", shell.source)
        with self.assertRaises(FrozenInstanceError):
            error.op = "ADD"
        remaining = shell.remaining
        self.assertEqual(error.render(), error.render())
        self.assertIn("stack=[7, 0]", error.render())
        self.assertEqual(remaining, shell.remaining)
        shell.submit("x=9")
        self.assertIs(error, shell.last_failure)
        shell.undo()
        self.assertIs(error, shell.last_failure)
        self.assertEqual(shell.variables["x"], 0)

    def test_definition_chain_and_error_before_execution(self):
        shell = c.Console(optimize=True)
        shell.submit("fn half(x)=x/0; fn use(x)=half(x)+2;")
        error = self.reject(shell, "use(10)")
        self.assertEqual((error.calls, error.stack), (("use", "half"), (10, 0)))
        self.assertIn("saved definition", error.render())
        self.assertIn("use -> half", error.render())
        typo = self.reject(shell, "missing")
        self.assertEqual((typo.step, typo.pc, typo.op, typo.calls), (None, None, None, ()))
        self.assertIn("before execution", typo.render())
        blocked = self.reject(shell, "input n;")
        self.assertEqual(blocked.phase, "console")
        shell.reset()
        self.assertIsNone(shell.last_failure)

    def test_limits_and_control_characters(self):
        shell = c.Console(output_limit=1)
        error = self.reject(shell, "print 1; print 9;")
        self.assertEqual((error.phase, error.op, error.stack, error.discarded_outputs),
                         ("limit", "PRINT", (9,), 1))
        unexpected = self.reject(shell, "print \x1b[2J;")
        self.assertEqual(unexpected.phase, "lex")
        self.assertNotIn("\x1b", unexpected.render())
        long_error = self.reject(shell, " " * 66000)
        self.assertEqual(len(long_error.source), 65536)
        self.assertLess(len(long_error.render()), 320)
        shell = c.Console(limit=3)
        refused = self.reject(shell, "1+2")
        self.assertEqual((refused.phase, refused.step, refused.pc, refused.op, refused.stack),
                         ("limit", 4, 3, "ADD", (1, 2)))

    def test_script_and_no_failure(self):
        shell = c.Console()
        stdout, stderr = StringIO(), StringIO()
        script = (Path(__file__).resolve().parents[1] / "examples/postmortem.repl").read_text(
            encoding="utf-8")
        status = repl(shell, StringIO(":last\n" + script), stdout, stderr)
        self.assertEqual((status, stdout.getvalue()), (1, "7\n"))
        self.assertIn("no failed entry since reset", stderr.getvalue())
        self.assertIn("discarded prints=1", stderr.getvalue())
        self.assertNotIn("print 100;", shell.source)
