"""Watchpoints, precise reverse stepping and debugger session behavior."""
from io import StringIO
import unittest

from chalkstep import Change, ChalkError, Machine, compile_source
from chalkstep.debugger import debug_session


class ReversibleMachine(unittest.TestCase):
    def test_backwards_through_every_op_and_replay(self):
        source = """input k;
let i = 3;
while i {
    let i2 = k * i / 2 % 3;
    assert (!0 && (i2 != 4 || k == 1)) && k >= -5 && k <= 5;
    print i2 + 2 - i;
    if (k < 2) == (i > 0) { print k; } else { print -k; }
    i = i - 1;
}"""
        vm = Machine(compile_source(source), inputs={"k": 3}, history=2000)
        expected = list(vm.trace())
        result = vm.run()
        self.assertGreater(len(expected), 100)
        for row in reversed(expected):
            self.assertEqual(vm.back(), "instruction")
            self.assertEqual(vm.pc, row.pc)
            self.assertEqual(vm.stack, row.before)
            self.assertEqual(vm.steps, row.step - 1)
            self.assertFalse(vm.halted)
            if row.write:
                self.assertEqual(vm.slots[row.write[0]], row.write[1])
        self.assertEqual(vm.history_size, 0)
        self.assertEqual(vm.variables, {})
        self.assertEqual(vm.output, ())
        self.assertEqual(expected, list(vm.trace()))
        self.assertEqual(vm.run(), result)
        self.assertEqual(vm.spent, result.steps * 2)

    def test_rewind_does_not_extend_fuel(self):
        vm = Machine(compile_source("print 1;"), limit=3, history=4)
        for _ in range(3):
            vm.step()
            vm.back()
        self.assertEqual(vm.steps, 0)
        self.assertEqual(vm.spent, 3)
        with self.assertRaisesRegex(ChalkError, "limit"):
            vm.step()
        self.assertEqual(vm.history_size, 0)
        vm.restart()
        self.assertEqual(vm.spent, 0)

    def test_history_eviction_is_atomic(self):
        vm = Machine(compile_source("print 6 * 7;"), history=2)
        result = vm.run()
        self.assertEqual(vm.history_size, 2)
        with self.assertRaisesRegex(ValueError, "statement"):
            vm.previous_statement()
        self.assertEqual(vm.run(), result)
        vm.back()
        vm.back()
        self.assertEqual(vm.output, ())
        self.assertEqual(vm.stack, (42,))
        with self.assertRaisesRegex(ValueError, "instruction"):
            vm.back()
        for bad in (-1, 65537, 2.0, True):
            with self.assertRaises(ValueError):
                Machine(vm.program, history=bad)
        plain = Machine(vm.program)
        plain.run()
        with self.assertRaises(ValueError):
            plain.back()

    def test_watchpoint_shadow_clear_and_equal_write(self):
        vm = Machine(compile_source("let x = 1; x = 1; { let x = x + 1; } x = 3;"), history=100)
        with self.assertRaises(ValueError):
            vm.watch("absent")
        vm.watch("x")
        actual = []
        while vm.resume() == "watchpoint":
            watch = vm.last_watch
            self.assertIsInstance(watch, Change)
            actual.append((watch.slot, watch.old, watch.new, vm.variables["x"]))
        self.assertEqual(actual, [(0, None, 1, 1), (1, None, 2, 2),
                                  (1, 2, None, 1), (0, 1, 3, 3)])
        self.assertIsNone(vm.last_watch)
        vm.restart()
        self.assertEqual(vm.watchpoints, {"x"})
        self.assertEqual(vm.resume(), "watchpoint")
        hit = vm.last_watch
        vm.back()
        self.assertIsNone(vm.last_watch)
        self.assertEqual(vm.resume(), "watchpoint")
        self.assertEqual(vm.last_watch, hit)
        vm.unwatch("x")
        self.assertEqual(vm.resume(), "halt")

    def test_watchpoint_and_breakpoint_order(self):
        vm = Machine(compile_source("input x;\nprint x;"), inputs={"x": 0}, history=20)
        vm.watch("x")
        vm.add_breakpoint(2)
        self.assertEqual(vm.resume(), "watchpoint")
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.resume(), "halt")
        self.assertEqual(vm.previous_statement(), "statement")
        self.assertEqual(vm.output, ())
        self.assertEqual(vm.resume(), "halt")
        self.assertEqual(vm.output, (0,))

    def test_fault_does_not_add_to_history(self):
        vm = Machine(compile_source("print 7 / 0;"), history=16)
        with self.assertRaises(ChalkError):
            vm.run()
        self.assertEqual(vm.history_size, 3)
        self.assertEqual(vm.stack, (7, 0))
        vm.back()
        self.assertEqual(vm.stack, (7,))
        vm.previous_statement()
        self.assertEqual(vm.steps, 0)

    def test_script_can_rewind_output_after_halt(self):
        vm = Machine(compile_source("let n = 2;\nprint n;"), history=32)
        commands = "watch n\nc\nback\nunwatch n\nc\nprev\noutput\nlist\nc\noutput\nq\n"
        out, err = StringIO(), StringIO()
        self.assertEqual(debug_session(vm, StringIO(commands), out, err), 0)
        self.assertEqual(out.getvalue(), "2\n2\n")
        self.assertIn("watchpoint  pc=", err.getvalue())
        self.assertIn("rewound statement", err.getvalue())
        self.assertIn("output=[]", err.getvalue())
        self.assertIn("output=[2]", err.getvalue())
        self.assertEqual(vm.output, (2,))
