"""Model reverse stops by indexing a separate, history-free forward execution."""

import unittest

from chalkstep import Machine, compile_source, save_session


SOURCE = """fn inc(x) = x + 1;
fn twice(x) = inc(inc(x));
input n;
let x = 90;
while n {
    let x = n;
    x = x;
    print twice(x);
    n = n - 1;
}
print x;"""
LINES = {1: "1 / (x - 2) == 1", 2: "x == 1", 3: None, 4: None,
         6: "x == 90", 7: "x == 2", 11: None}


def snapshot(vm):
    return (vm.steps, vm.pc, vm.halted, vm.stack, vm.slots, vm.output,
            vm.frames, dict(vm.variables))


def forward(program):
    vm = Machine(program, inputs={"n": 3}, history=0)
    states, events = [snapshot(vm)], []
    while not vm.halted:
        events.append(vm.step())
        states.append(snapshot(vm))
    return states, events


def expected_stops(program, states, events, floor, lines, watches):
    # Keyed by logical time, so a marker overrides the preceding write if
    # they occupy the same instant. Evaluate conditions with plain integers.
    stops = {}
    for i in range(floor, len(events)):
        event = events[i]
        if event.write and i + 1 < len(events):
            slot, old, new = event.write
            if old != new and program.slots[slot] in watches:
                stops[i + 1] = ("watchpoint", event)
        if event.op in ("MARK", "SITE") and event.line in lines:
            x = states[i][-1].get("x")
            if event.line == 1 and x == 2:
                stops[i] = ("condition-error", event)
            elif lines[event.line] is None or x == {1: 3, 2: 1, 6: 90, 7: 2}[event.line]:
                stops[i] = ("breakpoint", event)
    return stops


class ReverseContinueOracle(unittest.TestCase):
    def test_walk_matches_forward_timeline(self):
        program = compile_source(SOURCE)
        states, events = forward(program)
        end = len(events)
        self.assertEqual((5, 4, 3, 90), states[-1][5])
        final_clear = max(i for i, e in enumerate(events) if e.op == "CLEAR")
        final_mark = max(i for i, e in enumerate(events) if e.op == "MARK")
        cases = (
            (0, LINES, ("x", "n")), (0, LINES, ()), (0, {}, ("x", "n")),
            (0, {}, ()), (end, LINES, ("x", "n")),
            (final_clear, {}, ("x",)), (final_clear + 1, {}, ("x",)),
            (final_mark, {11: None}, ()), (final_mark + 1, {11: None}, ()),
        )
        for floor, lines, watches in cases:
            with self.subTest(floor=floor, lines=lines, watches=watches):
                vm = Machine(program, inputs={"n": 3}, history=end-floor, limit=end)
                # Earlier settings must not leak into the new reverse search.
                vm.add_breakpoint(8)
                vm.watch("n")
                vm.run()
                vm.remove_breakpoint(8)
                vm.unwatch("n")
                for line, condition in lines.items():
                    vm.add_breakpoint(line, condition=condition)
                for name in watches:
                    vm.watch(name)

                stops = expected_stops(program, states, events, floor, lines, watches)
                for step in sorted(stops, reverse=True):
                    reason, event = stops[step]
                    self.assertEqual(reason, vm.reverse_continue(), step)
                    self.assertEqual(states[step], snapshot(vm))
                    self.assertEqual((end, step - floor), (vm.spent, vm.history_size))
                    if reason == "watchpoint":
                        change = vm.last_watch
                        self.assertEqual(event.pc, change.pc)
                        self.assertEqual(event.write, (change.slot, change.old, change.new))
                    elif reason == "condition-error":
                        self.assertEqual("division by zero", vm.last_condition_error.message)

                # An unsuccessful search cannot consume history, even if it
                # scanned many frames. Prove the remaining events still undo.
                before = save_session(vm), snapshot(vm), vm.last_watch, vm.last_condition_error
                with self.assertRaises(ValueError):
                    vm.reverse_continue()
                after = save_session(vm), snapshot(vm), vm.last_watch, vm.last_condition_error
                self.assertEqual(before, after)
                for step in range(vm.steps - 1, floor - 1, -1):
                    self.assertEqual("instruction", vm.back())
                    self.assertEqual(states[step], snapshot(vm))
                self.assertEqual((end, 0), (vm.spent, vm.history_size))
