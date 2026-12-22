"""Compare a retained timeline with an independent forward-only recording."""
import unittest

from chalkstep import ChalkError, Machine, compile_source, restore_session, save_session


SOURCE = """fn square(x) = x * x;
fn pair(x) = square(x) + square(x - 1);
fn delta(x) = 9 - pair(x);
input n;
let total = 0;
while n > 0 {
    let value = delta(n);
    n = n;
    total = total + value;
    print total;
    n = n - 1;
}
print total;
"""


def state(vm):
    return (vm.steps, vm.pc, vm.halted, vm.stack, vm.slots, vm.variables, vm.frames, vm.output)


class TimelineOracle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.program = compile_source(SOURCE)
        forward = Machine(cls.program, inputs={"n": 3}, history=0)
        events = []
        cls.states = [state(forward)]
        while not forward.halted:
            events.append(forward.step())
            cls.states.append(state(forward))
        cls.events = tuple(events)

    def test_every_boundary_including_halt(self):
        self.assertEqual(self.states[-1][-1], (-4, 0, 8, 8))
        self.assertEqual(self.events[-1].op, "HALT")
        self.assertIsNone(self.events[-1].next_pc)
        for cap in (0, 1, 4, 17, len(self.events)):
            vm = Machine(self.program, inputs={"n": 3}, history=cap)
            for count, expected in enumerate(self.states):
                with self.subTest(cap=cap, count=count):
                    # No Trace objects are requested during forward execution here.
                    if count:
                        vm.run_for(1)
                    retained = self.events[max(0, count - cap):count]
                    self.assertEqual(vm.recent(), retained[-10:])
                    self.assertEqual(vm.recent(limit=1), retained[-1:])
                    self.assertEqual(vm.recent(limit=17), retained[-17:])
                    self.assertEqual((state(vm), vm.spent, vm.history_size),
                                     (expected, count, len(retained)))

    def test_rewind_bounds_restore_and_reexecution(self):
        n = len(self.events)
        nested = next(i for i, s in enumerate(self.states) if len(s[-2]) == 3)
        for cap in (0, 1, 7, 24, n):
            vm = Machine(self.program, inputs={"n": 3}, history=cap)
            vm.run()
            floor = n - cap  # number of irrevocably evicted steps
            saved = save_session(vm)
            for invalid in (floor, n + 1, -1, 0, True, float(n)):
                with self.assertRaises((ValueError, TypeError)):
                    vm.rewind(invalid)
                self.assertEqual((state(vm), save_session(vm)), (self.states[n], saved))
            for target in sorted({floor + 1, n - 3, nested + 1, n}):
                if not floor < target <= n:
                    continue
                with self.subTest(cap=cap, target=target):
                    vm = restore_session(saved)
                    old = vm.recent()
                    vm.rewind(target)
                    cursor = target - 1
                    self.assertEqual(state(vm), self.states[cursor])
                    self.assertEqual((vm.history_size, vm.spent), (cursor - floor, n))
                    self.assertEqual(old, self.events[floor:][-10:])
                    # Replay must not resurrect evicted history after an undo.
                    vm = restore_session(save_session(vm))
                    self.assertEqual(state(vm), self.states[cursor])
                    self.assertEqual(vm.recent(), self.events[floor:cursor][-10:])
                    self.assertEqual(tuple(vm.trace()), self.events[cursor:])
                    self.assertEqual((state(vm), vm.spent, vm.recent()),
                                     (self.states[n], n + n - cursor, old))

    def test_failed_instruction_is_not_a_history_entry(self):
        program = compile_source("fn ratio(x, y) = x / y;\nprint 7;\nprint 3 + ratio(9, 0);")
        forward = Machine(program)
        events = []
        with self.assertRaises(ChalkError) as baseline:
            for event in forward.trace():
                events.append(event)
        self.assertEqual((baseline.exception.phase, forward.stack), ("runtime", (3, 9, 0)))
        vm = Machine(program, history=5)
        for attempt in range(2):
            with self.assertRaises(ChalkError) as caught:
                vm.run()
            self.assertEqual(caught.exception.span, baseline.exception.span)
            self.assertEqual(state(vm), state(forward))
            self.assertEqual(vm.recent(), tuple(events[-5:]))
            self.assertEqual(vm.spent, len(events) + attempt * 5)
            if not attempt:
                vm.rewind(events[-5].step)
                vm = restore_session(save_session(vm))
                self.assertEqual(vm.recent(), ())

    def test_budget_exhaustion_after_rewind(self):
        vm = Machine(compile_source("print 7;"), history=3, limit=3)
        vm.run_for(3)
        vm.rewind(2)
        self.assertEqual((vm.steps, vm.spent, vm.output), (1, 3, ()))
        before = state(vm), vm.recent(), save_session(vm)
        with self.assertRaises(ChalkError) as caught:
            vm.step()
        self.assertEqual(caught.exception.phase, "limit")
        self.assertEqual((state(vm), vm.recent(), save_session(vm)), before)
