"""Debugger probes use language arithmetic without changing guest state."""
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import unittest

from chalkstep import ChalkError, Machine, Span, compile_source, restore_session, save_session
from chalkstep.debugger import debug_session
from chalkstep.probe import MAX_PROBES

ROOT = Path(__file__).resolve().parents[1]
GCD = compile_source((ROOT / "examples/gcd.chalk").read_text(encoding="utf-8"))


class ConditionalBreakpoints(unittest.TestCase):
    def test_read_only_evaluation_and_short_circuiting(self):
        vm = Machine(GCD, history=128)
        vm.add_breakpoint(5, condition="b < 200")
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.variables, {"a": 462, "b": 147})
        before = save_session(vm)
        self.assertEqual(vm.inspect("a % b"), 21)
        self.assertEqual(vm.inspect("-a / b"), -3)
        self.assertEqual(vm.inspect("b != 0 && a / b >= 3"), 1)
        self.assertEqual(vm.inspect("0 && (1 / 0)"), 0)
        self.assertEqual(vm.inspect("a // harmless comment"), 462)
        self.assertEqual(before, save_session(vm))
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.variables, {"a": 147, "b": 21})
        self.assertEqual(vm.resume(), "halt")
        self.assertEqual(vm.output, (21,))
        self.assertEqual(vm.steps, 74)
        self.assertEqual(vm.spent, 74)

    def test_single_expression_boundary(self):
        vm = Machine(GCD)
        vm.add_breakpoint(5)
        vm.resume()
        before = save_session(vm)
        for bad in ("a = 0", "a; print 12", "a; while 1 {}", "a();", "print a",
                    "1; assert 0;", "input a;", "a.b", "__import__('os')", "9" * 513,
                    "0 && missing", "", "a +", "let x = 1;"):
            with self.assertRaises(ChalkError) as caught:
                vm.inspect(bad)
            self.assertEqual(caught.exception.phase, "condition")
        self.assertEqual(before, save_session(vm))
        with self.assertRaises(ChalkError) as caught:
            vm.inspect("a / (b - b)")
        self.assertEqual(caught.exception.span, Span(2, 3))

    def test_unbound_and_arithmetic_failures_pause_without_committing(self):
        for expression in ("a == 0", "4 / 0"):
            vm = Machine(GCD)
            vm.add_breakpoint(2, condition=expression)
            self.assertEqual(vm.resume(), "condition-error")
            self.assertEqual(vm.last_condition_error.phase, "condition")
            self.assertEqual(vm.steps, 0)
            self.assertEqual(vm.variables, {})
            self.assertEqual(vm.resume(), "halt")
            self.assertIsNone(vm.last_condition_error)

    def test_shadowed_variable_and_replacement(self):
        vm = Machine(compile_source("let x = 1;\n{ let x = 2;\nprint x; }\nprint x;"))
        vm.add_breakpoint(3, condition="x == 2")
        vm.add_breakpoint(4, condition="x == 1")
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.inspect("x"), 2)
        vm.add_breakpoint(3)
        self.assertEqual(vm.conditions, {4: "x == 1"})
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.inspect("x"), 1)
        vm.remove_breakpoint(4)
        self.assertEqual(vm.conditions, {})

    def test_failed_condition_installation_is_atomic(self):
        vm = Machine(compile_source("print 1;\n" * (MAX_PROBES + 1)))
        for line in range(1, MAX_PROBES + 1):
            vm.add_breakpoint(line, condition="0")
        with self.assertRaises(ValueError):
            vm.add_breakpoint(MAX_PROBES + 1, condition="1")
        with self.assertRaises(ChalkError):
            vm.add_breakpoint(1, condition="1; print 5;")
        self.assertEqual(vm.conditions[1], "0")
        self.assertEqual(len(vm.breakpoints), MAX_PROBES)
        self.assertEqual(vm.resume(), "halt")

    def test_condition_bookmarks(self):
        vm = Machine(GCD, history=10)
        vm.add_breakpoint(5, condition="b < 200")
        vm.resume()
        data = json.loads(save_session(vm))
        restored = restore_session(save_session(vm))
        self.assertEqual(restored.conditions, vm.conditions)
        self.assertEqual(restored.resume(), "breakpoint")
        self.assertEqual(restored.variables["b"], 21)
        for bad in ([[1, "1"]], [[5, "1; print 7"]], [[5, 1]], [[5, "1"], [5, "2"]]):
            with self.assertRaises(ChalkError):
                restore_session(json.dumps(data | {"conditions": bad}))

    def test_failed_interactive_probe_keeps_guest_running(self):
        vm = Machine(GCD)
        out, err = StringIO(), StringIO()
        script = "value 1 / 0\nwhen 5 a = 3\nwhen 2 a > 0\nc\ndelete 2\nc\nq\n"
        self.assertEqual(debug_session(vm, StringIO(script), out, err), 0)
        self.assertIn("condition-error", err.getvalue())
        self.assertIn("division by zero", err.getvalue())
        self.assertIn("not bound", err.getvalue())
        self.assertEqual(out.getvalue(), "21\n")
        self.assertEqual(vm.spent, 74)

    def test_commands_and_cli(self):
        script = (ROOT / "examples/conditions.txt").read_text(encoding="utf-8")
        out, err = StringIO(), StringIO()
        status = debug_session(Machine(GCD), StringIO(script), out, err)
        self.assertEqual((status, out.getvalue()), (0, "21\n"))
        self.assertIn("value = 21", err.getvalue())
        self.assertIn("value = 1", err.getvalue())
        proc = subprocess.run([sys.executable, "-m", "chalkstep", "debug", "examples/gcd.chalk",
                               "--when", "5=b < 200"], cwd=ROOT, input="c\nq\n", text=True,
                              capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("'b': 147", proc.stderr)
