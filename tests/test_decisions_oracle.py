"""Trace a parallel stack of dynamic producers, then query historical branches."""
from itertools import islice
import unittest

from chalkstep import ChalkError, Machine, compile_source, restore_session, save_session


def trace_graph(vm):
    """Build the complete current timeline independently of retained undo data."""
    fresh = Machine(vm.program, inputs=vm.inputs, limit=vm.limit)
    graph, writers, stack, decisions = {}, {}, [], []
    for e in islice(fresh.trace(), vm.steps):
        if e.op in {"MARK", "SITE", "JUMP", "HALT"}:
            continue
        if e.op == "CLEAR":
            writers.pop(e.arg, None)
            continue
        if e.op in {"PRINT", "ASSERT"}:
            stack.pop()
            continue
        if e.op == "JZ":
            parents = (stack.pop(),)
            value = e.before[-1]
            target = e.arg if value == 0 else e.pc + 1
            prefix = vm.program.source[:e.start]
            line, col = prefix.count("\n") + 1, len(prefix) - prefix.rfind("\n")
            decisions.append((e.step, e.pc, value, target, line, col))
        elif e.op in {"STORE", "INPUT"}:
            parents = (stack.pop(),) if e.op == "STORE" else ()
            value = e.write[2]
            writers[e.arg] = e.step
        else:
            # For each produced value, keep the untouched prefix by position.
            base = len(e.after) - 1
            parents = (writers[e.arg],) if e.op == "LOAD" else tuple(stack[base:])
            value = e.after[-1]
            stack[base:] = [e.step]
        graph[e.step] = (e.pc, e.op, e.arg, value, parents)
    return graph, decisions


class DecisionsOracle(unittest.TestCase):
    def check(self, vm):
        before = save_session(vm)
        graph, all_decisions = trace_graph(vm)
        floor = vm.steps - vm.history_size
        retained = [item for item in all_decisions if item[0] > floor]
        for size in (None, 1, 3, 10):
            actual = vm.decisions() if size is None else vm.decisions(limit=size)
            self.assertEqual([(d.step, d.pc, d.value, d.next_pc, d.line, d.column)
                              for d in actual], retained[-(size or 10):])

        for root, _, value, *_ in retained:
            todo, full = [root], set()
            while todo:
                step = todo.pop()
                if step not in full:
                    full.add(step)
                    todo.extend(graph[step][-1])
            for cap in (1, 4, 64):
                with self.subTest(branch=root, history=vm.history_size, cap=cap):
                    kept = sorted(s for s in full if s > floor)[-cap:]
                    expected = []
                    for step in kept:
                        pc, op, arg, result, parents = graph[step]
                        links = tuple(p if p in kept else None for p in parents)
                        operands = tuple(graph[p][3] for p in parents)
                        expected.append((step, pc, op, arg, result, operands, links))
                    why = vm.why(branch=root, max_nodes=cap)
                    self.assertEqual((why.root, why.value), (root, value))
                    self.assertIs(why.complete, len(kept) == len(full))
                    self.assertEqual([(n.step, n.pc, n.op, n.arg, n.value, n.operands, n.parents)
                                      for n in why.nodes], expected)
        self.assertEqual(before, save_session(vm))

    def test_repeated_guards_and_nested_calls(self):
        program = compile_source("""
            fn shift(x) = x - 2;
            fn eligible(x) = shift(x) && (x + x > 0);
            input n;
            while n >= 0 {
                if eligible(n) { print n; }
                if 17 + (n || 1) {}
                n = n - 1;
            }
        """)
        for history in (0, 8, 57, 512):
            vm = Machine(program, inputs={"n": 3}, history=history)
            self.assertEqual(vm.run().output, (3, 1))
            self.check(vm)

    def test_identical_successors_and_reexecution(self):
        program = compile_source("// 🦉\r\n\tinput x; if x {}")
        for value in (-(1 << 63), 0, 7):
            for history in (1, 16):
                vm = Machine(program, inputs={"x": value}, history=history)
                event = next(e for e in vm.trace() if e.op == "JZ")
                self.assertEqual(event.arg, event.pc + 1)
                self.check(vm)
                vm.back()
                self.check(vm)
                restored = restore_session(save_session(vm))
                self.assertEqual(restored.step(), event)
                self.assertGreater(restored.spent, restored.steps)
                self.check(restored)

    def test_later_fault_preserves_the_decision(self):
        vm = Machine(compile_source("if -3 { print 1 / 0; }"), history=12)
        with self.assertRaises(ChalkError):
            vm.run()
        self.check(vm)


if __name__ == "__main__":
    unittest.main()
