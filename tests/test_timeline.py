"""Reverse stop priority, probe failures and exact historical records."""
from io import StringIO
from pathlib import Path
import unittest

from chalkstep import Machine, compile_source, restore_session, save_session
from chalkstep.debugger import debug_session


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def gcd(history=128):
    return Machine(compile_source((EXAMPLES / "gcd.chalk").read_text(encoding="utf-8")), history=history)


class TimelineTests(unittest.TestCase):
    def test_an_earlier_conditional_then_two_watches(self):
        vm = gcd()
        forward = tuple(vm.trace())
        vm.add_breakpoint(5, condition="b > 100")
        self.assertEqual(vm.reverse_continue(), "breakpoint")
        self.assertEqual((vm.steps, vm.spent, vm.variables["b"]), (29, 74, 147))
        self.assertEqual(vm.recent(), forward[19:29])
        vm.watch("remainder")
        self.assertEqual(vm.reverse_continue(), "watchpoint")
        self.assertEqual((vm.steps, vm.last_watch.old, vm.last_watch.new), (23, 147, None))
        self.assertEqual(vm.reverse_continue(), "watchpoint")
        self.assertEqual((vm.steps, vm.last_watch.old, vm.last_watch.new), (16, None, 147))
        self.assertEqual(vm.recent(2), forward[14:16])
        self.assertEqual(restore_session(save_session(vm)).last_watch, vm.last_watch)
        vm.rewind(15)
        self.assertEqual((vm.steps, vm.pc, vm.stack), (14, 14, (1071, 462)))
        self.assertEqual(vm.step(), forward[14])
        self.assertEqual(vm.why(stack=0).value, 147)
        self.assertEqual(vm.run().output, (21,))
        self.assertEqual((vm.spent, vm.steps), (134, 74))

    def test_reverse_prefers_entry_over_previous_write_at_same_time(self):
        vm = Machine(compile_source("let x=1;\nprint x;\n"), history=10)
        vm.run()
        vm.watch("x")
        vm.add_breakpoint(2)
        self.assertEqual(vm.reverse_continue(), "breakpoint")
        self.assertEqual(vm.steps, 3)
        self.assertIsNone(vm.last_watch)
        with self.assertRaises(ValueError):
            vm.reverse_continue()
        self.assertEqual(vm.resume(), "halt")
        vm.add_breakpoint(2, condition="x == 0")
        self.assertEqual(vm.reverse_continue(), "watchpoint")
        self.assertEqual(vm.steps, 3)
        vm.add_breakpoint(2)
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.steps, 3)

    def test_reverse_condition_error_can_be_resumed(self):
        vm = Machine(compile_source("let x=1;\nprint x;"), history=30)
        vm.run()
        vm.add_breakpoint(2, condition="5 / (x - 1)")
        self.assertEqual(vm.reverse_continue(), "condition-error")
        self.assertIn("division by zero", vm.last_condition_error.message)
        self.assertEqual(vm.steps, 3)
        self.assertEqual(vm.output, ())
        self.assertEqual(vm.resume(), "halt")
        self.assertIsNone(vm.last_condition_error)
        self.assertEqual(vm.output, (1,))

    def test_probe_uses_retired_shadow_after_scope_exit(self):
        source = "let x=1;\n{\n let x=2;\n print x;\n}\nprint x;"
        vm = Machine(compile_source(source), history=50)
        self.assertEqual(vm.run().output, (2, 1))
        vm.add_breakpoint(4, condition="x == 2")
        vm.add_breakpoint(6, condition="x == 2")
        self.assertEqual(vm.reverse_continue(), "breakpoint")
        self.assertEqual(vm.variables["x"], 2)
        self.assertEqual(vm.output, ())
        self.assertEqual(vm.inspect("x"), 2)
        self.assertEqual(vm.resume(), "halt")
        self.assertEqual(vm.output, (2, 1))

    def test_invalid_requests_and_no_stop_are_atomic(self):
        vm = gcd(history=5)
        vm.run()
        vm.add_breakpoint(5)
        before = save_session(vm)
        with self.assertRaises(ValueError):
            vm.reverse_continue()
        for step in [True, 0.0, 0, -1, 69, 75, "70"]:
            with self.assertRaises(ValueError):
                vm.rewind(step)
        for count in (False, 2.0, 0, 1025):
            with self.assertRaises(ValueError):
                vm.recent(count)
        self.assertEqual(save_session(vm), before)
        vm.rewind(70)
        self.assertEqual(vm.steps, 69)
        self.assertEqual(vm.recent(), ())
        self.assertEqual(vm.spent, 74)

    def test_scripted_history_commands(self):
        vm = gcd()
        commands = (EXAMPLES / "timeline.txt").read_text(encoding="utf-8")
        out, err = StringIO(), StringIO()
        self.assertEqual(debug_session(vm, StringIO(commands), out, err), 0)
        self.assertEqual(out.getvalue(), "21\n21\n")
        shown = err.getvalue()
        self.assertIn("#15  pc=14  5:23  MOD  [1071, 462] -> [147]", shown)
        self.assertIn("#16  pc=15  5:9  STORE 2  [147] -> []  slot 2 None -> 147", shown)
        self.assertIn("value = 147", shown)
        self.assertIn("rewound before #15  pc=14", shown)
        self.assertEqual(shown.count("reversed to earlier stop"), 3)
        self.assertEqual(vm.spent, 134)
