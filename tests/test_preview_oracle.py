"""Differential tests for lookahead at a committed instruction boundary."""
import unittest

from chalkstep import (
    ChalkError, Machine, OutputLimit, Trace, compile_source, interpret,
    restore_session, save_session,
)
from chalkstep.verify import OPCODES


SOURCE = """// λ  Write zero as well as negative values.
fn square(x) = x * x;
fn pair(x) = square(x) + square(x - 1);
input n;
while n > 0 {
    let v = pair(n);
    if n % 2 == 0 && v >= 1 { print v; } else { print -v; }
    n = n - 1;
}
assert n <= 0 && n < 1 && n != 7;
print !n;
print n || -7 / 3;
print -7 % 3;
n = n;
print n;
"""
# pair(3), pair(2), pair(1) are 13, 5, 1. Only even n prints positively.
EXPECTED = (-13, 5, -1, 1, 1, -1, 0)
MIN = -(1 << 63)
MAX = (1 << 63) - 1


def fault(error):
    return type(error), error.phase, error.message, error.span, getattr(error, "limit", None)


def snapshot(vm):
    # The session encodes charged work and pause flags, but deliberately
    # omits slots, the stack, trace contents and the last probe diagnostic.
    return (save_session(vm), vm.pc, vm.halted, vm.stack, vm.slots, vm.frames,
            vm.output, vm.history_size, vm.recent(1024), vm.last_watch,
            fault(vm.last_condition_error) if vm.last_condition_error else None)


class PreviewOracle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.program = compile_source(SOURCE)
        forward = Machine(cls.program, inputs={"n": 3}, history=0)
        cls.events = tuple(forward.trace())

    def test_forward_coverage(self):
        self.assertEqual({e.op for e in self.events}, OPCODES)
        self.assertEqual(tuple(e.printed for e in self.events if e.op == "PRINT"), EXPECTED)
        self.assertEqual(interpret(SOURCE, inputs={"n": 3}).output, EXPECTED)
        self.assertIn((0, 0, 0), [e.write for e in self.events])
        self.assertIsNone(self.events[-1].next_pc)

    def stable_preview(self, vm, expected):
        before = snapshot(vm)
        for _ in range(2):
            actual = vm.preview()
            self.assertEqual(actual, expected)
            self.assertEqual(snapshot(vm), before)
        return actual

    def test_every_opcode_at_capacity(self):
        for cap in (0, 1, 5):
            vm = Machine(self.program, inputs={"n": 3}, history=cap,
                         limit=len(self.events), output_limit=len(EXPECTED))
            for event in self.events:
                with self.subTest(history=cap, step=event.step, op=event.op):
                    prediction = self.stable_preview(vm, event)
                    self.assertIsInstance(prediction, Trace)
                    if event.step == 1:
                        with self.assertRaises(AttributeError):
                            prediction.pc = -1
                    self.assertEqual(vm.step(), prediction)
            self.assertEqual(vm.output, EXPECTED)
            # HALT was committed at the exact hard limit.
            self.assertIsNone(self.stable_preview(vm, None))

    def test_preview_fault_matches_real_fault(self):
        # The instruction budget wins when the PRINT would also exceed its cap.
        for source, options, opcode, phase, error_type in (
            ("assert 0;", {}, "ASSERT", "runtime", ChalkError),
            ("print 7 / 0;", {}, "DIV", "runtime", ChalkError),
            ("print 7 % 0;", {}, "MOD", "runtime", ChalkError),
            (f"print -({MIN});", {}, "NEG", "runtime", ChalkError),
            (f"print {MIN} / -1;", {}, "DIV", "runtime", ChalkError),
            (f"print {MAX} + 1;", {}, "ADD", "runtime", ChalkError),
            (f"print {MIN} - 1;", {}, "SUB", "runtime", ChalkError),
            (f"print {MAX} * 2;", {}, "MUL", "runtime", ChalkError),
            ("print 0;", {"output_limit": 0}, "PRINT", "limit", OutputLimit),
            ("print 8; print 9;", {"output_limit": 1}, "PRINT", "limit", OutputLimit),
            ("print 8;", {"limit": 2, "output_limit": 0}, "PRINT", "limit", ChalkError),
            ("print 8;", {"limit": 3}, "HALT", "limit", ChalkError),
        ):
            program = compile_source(source)
            forward = Machine(program, **options)
            with self.assertRaises(ChalkError) as caught:
                forward.run()
            error = caught.exception
            self.assertEqual((forward.instruction.op, error.phase, type(error)),
                             (opcode, phase, error_type))
            for cap in (0, 1, 5):
                with self.subTest(source=source, options=options, history=cap):
                    vm = Machine(program, history=cap, **options)
                    for _ in range(forward.steps):
                        vm.step()
                    before = snapshot(vm)
                    for action in (vm.preview, vm.preview, vm.step):
                        with self.assertRaises(ChalkError) as failed:
                            action()
                        self.assertEqual(fault(failed.exception), fault(error))
                        self.assertEqual(snapshot(vm), before)

    def test_paused_preview_preserves_stop_and_resume_behavior(self):
        program = compile_source("let x = 1;\nx = x + 1;\nprint x;")
        events = tuple(Machine(program).trace())
        vm = Machine(program, history=1)
        vm.watch("x")
        vm.add_breakpoint(2, condition="1 / (x - 1)")
        vm.add_pc_breakpoint(next(e.pc for e in events if e.op == "PRINT"))
        for stop in ("watchpoint", "condition-error", "watchpoint", "breakpoint", "halt"):
            self.assertEqual(vm.resume(), stop)
            self.stable_preview(vm, None if vm.halted else events[vm.steps])
        self.assertEqual(vm.output, (2,))

    def test_restored_rewind_uses_logical_step_and_charged_budget(self):
        program = compile_source("print 9;")
        events = tuple(Machine(program).trace())
        vm = Machine(program, limit=5, history=3, output_limit=1)
        vm.run_for(3)
        vm.rewind(2)
        vm = restore_session(save_session(vm))
        self.assertEqual((vm.output, vm.steps, vm.spent), ((), 1, 3))
        for expected in events[1:3]:
            self.stable_preview(vm, expected)
            self.assertEqual(vm.step(), expected)
        self.assertEqual((vm.output, vm.steps, vm.spent), ((9,), 3, 5))
        before = snapshot(vm)
        with self.assertRaises(ChalkError) as caught:
            vm.preview()
        self.assertEqual(caught.exception.phase, "limit")
        self.assertEqual(snapshot(vm), before)
