"""Differential tests for reversible execution, using only the public API."""

import random
import unittest

from chalkstep import ChalkError, Machine, compile_source, interpret


SOURCE = """input n;
input delta;
let acc = 3;
while n {
    let saved = acc;
    if n % 2 {
        let acc = saved + delta / n;
        print acc;
    } else {
        acc = acc + delta % n;
        print acc;
    }
    { let delta = -delta; acc = acc + delta; }
    assert n == 1 || 9 / (n - 1);
    n = n - 1;
}
print acc;"""
INPUTS = {"n": 5, "delta": -11}


def snapshot(vm):
    """Copy values by content so later mutations cannot change the oracle."""
    return (
        vm.steps,
        vm.pc,
        vm.halted,
        tuple(vm.stack),
        tuple(vm.slots),
        dict(vm.variables),
        tuple(vm.output),
    )


class ReverseOracle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The baseline only walks forward. No reverse operations or history.
        cls.program = compile_source(SOURCE)
        forward = Machine(cls.program, inputs=INPUTS.copy(), history=0)
        cls.states = [snapshot(forward)]
        cls.events = []
        while not forward.halted:
            cls.events.append(forward.step())
            cls.states.append(snapshot(forward))

    def test_baseline(self):
        reference = interpret(SOURCE, inputs=INPUTS.copy())
        self.assertEqual((1, 11, 19, 32, 32, 54), reference.output)
        self.assertEqual({"n": 0, "delta": -11, "acc": 54}, reference.globals)
        self.assertEqual((reference.globals, reference.output), self.states[-1][-2:])
        seen = {e.op for e in self.events}
        self.assertTrue({"CLEAR", "INPUT", "JUMP", "JZ", "HALT"} <= seen)

    def check_stream(self, capacity, actions):
        """Replay f=step, b=back and s=previous_statement against a timeline."""
        inputs = INPUTS.copy()
        vm = Machine(self.program, inputs=inputs, history=capacity, limit=len(actions) + 1)
        inputs.clear()  # Undoing INPUT and replaying it must use the original copy.
        cursor = floor = spent = 0
        for index, action in enumerate(actions):
            context = f"history={capacity}, operation={index} ({action}), step={cursor}"
            if action == "f":
                actual = vm.step()
                if cursor == len(self.events):
                    self.assertIsNone(actual, context)
                else:
                    self.assertEqual(self.events[cursor], actual, context)
                    cursor += 1
                    spent += 1
                    # Discarded states never return, even after backing up.
                    floor = max(floor, cursor - capacity)
            else:
                if action == "b":
                    target = cursor - 1
                    undo, label = vm.back, "instruction"
                else:
                    # A pending MARK at the current PC has not executed yet.
                    target = next(
                        (i for i in range(cursor - 1, floor - 1, -1)
                         if self.events[i].op == "MARK"),
                        -1,
                    )
                    undo, label = vm.previous_statement, "statement"
                if target < floor:
                    with self.assertRaises(ValueError, msg=context):
                        undo()
                else:
                    self.assertEqual(label, undo(), context)
                    cursor = target
            self.assertEqual(self.states[cursor], snapshot(vm), context)
            self.assertEqual(cursor - floor, vm.history_size, context)
            self.assertEqual(spent, vm.spent, context)

    def test_full_round_trip_and_every_statement(self):
        n = len(self.events)
        markers = sum(e.op == "MARK" for e in self.events)
        cycle = "f" * (n + 1) + "b" * (n + 1)
        self.check_stream(n, cycle + "f" * n + "s" * (markers + 1))

    def test_seeded_mixed_streams(self):
        n = len(self.events)
        rng = random.Random(0xC0FFEE)
        for capacity in (0, 1, 3, 9, 37, n):
            with self.subTest(capacity=capacity):
                mixed = "".join(rng.choice("fffffffbbs") for _ in range(600))
                actions = "f" * (n // 3) + mixed + "f" * (n + 1)
                self.check_stream(capacity, actions + "b" * (capacity + 1))

    def test_statement_boundary_and_atomic_failure(self):
        n = len(self.events)
        last_mark = max(i for i, e in enumerate(self.events) if e.op == "MARK")
        distance = n - last_mark
        # With the MARK just evicted, a failed scan must leave even the
        # underlying history intact, as verified by subsequent single undos.
        actions = "f" * n + "s" + "b" * distance
        self.check_stream(distance - 1, actions)
        self.check_stream(distance, actions)

    def test_rewind_does_not_refund_budget(self):
        vm = Machine(compile_source("print 9;"), limit=2, history=2)
        vm.step()
        vm.step()
        vm.back()
        before = snapshot(vm)
        with self.assertRaises(ChalkError) as caught:
            vm.step()
        self.assertEqual("limit", caught.exception.phase)
        self.assertEqual(before, snapshot(vm))
        self.assertEqual((1, 2, 1), (vm.steps, vm.spent, vm.history_size))
        self.assertEqual("statement", vm.previous_statement())
        self.assertEqual((0, 2, 0), (vm.steps, vm.spent, vm.history_size))

    def test_fault_never_creates_a_history_entry(self):
        program = compile_source("input d; print 7; print 27 / d;")
        vm = Machine(program, inputs={"d": 0}, limit=100, history=100)
        events = []
        while program.code[vm.pc].op != "DIV":
            self.assertFalse(vm.halted)
            events.append(vm.step())
        original = snapshot(vm)
        for replay in range(2):
            with self.assertRaises(ChalkError) as caught:
                vm.step()
            self.assertEqual("runtime", caught.exception.phase)
            self.assertEqual(original, snapshot(vm))
            self.assertEqual(len(events), vm.history_size)
            self.assertEqual(len(events) + replay, vm.spent)
            self.assertEqual("instruction", vm.back())
            self.assertEqual(events[-1], vm.step())


if __name__ == "__main__":
    unittest.main()
