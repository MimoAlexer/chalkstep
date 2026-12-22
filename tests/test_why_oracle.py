"""Build a full data-flow graph forward, then compare bounded backward queries."""
from itertools import islice
import unittest

from chalkstep import Machine, assemble, compile_source, restore_session, save_session


def forward(vm):
    """Only use the public trace, independently of the undo log and verifier."""
    graph, slots, stack, outputs = {}, {}, [], []
    fresh = Machine(vm.program, inputs=vm.inputs, limit=vm.limit)
    for e in islice(fresh.trace(), vm.steps):
        if e.op in {"MARK", "SITE", "JUMP", "HALT"}:
            continue
        if e.op == "CLEAR":
            slots.pop(e.arg, None)
            continue
        if e.op in {"ASSERT", "JZ"}:
            stack.pop()  # Decisions are not data dependencies.
            continue
        if e.op in {"STORE", "INPUT"}:
            parents = (stack.pop(),) if e.op == "STORE" else ()
            slots[e.arg] = e.step
            value = e.write[2]
        elif e.op == "PRINT":
            parents = (stack.pop(),)
            outputs.append(e.step)
            value = e.printed
        else:
            # Every remaining operation pushes exactly one result. Keep the
            # untouched bottom prefix and collect the rest left-to-right.
            base = len(e.after) - 1
            parents = (slots[e.arg],) if e.op == "LOAD" else tuple(stack[base:])
            stack[base:] = [e.step]
            value = e.after[-1]
        graph[e.step] = (e.pc, e.op, e.arg, value, parents)

    targets = {("stack", i): step for i, step in enumerate(stack)}
    targets.update({("output", i): step for i, step in enumerate(outputs, 1)})
    for slot in sorted(slots):
        targets["slot", slot] = targets["name", vm.program.slots[slot]] = slots[slot]
    return graph, targets


class WhyOracle(unittest.TestCase):
    def check_queries(self, vm):
        before = save_session(vm)
        graph, targets = forward(vm)
        self.assertTrue(targets)
        for (selector, key), root in targets.items():
            pending, full = [root], set()
            while pending:
                step = pending.pop()
                if step not in full:
                    full.add(step)
                    pending.extend(graph[step][-1])
            retained = sorted(s for s in full if s > vm.steps - vm.history_size)
            for cap in (1, 4, 64):
                with self.subTest(step=vm.steps, selector=selector, key=key, cap=cap):
                    kept = retained[-cap:]
                    expected = []
                    for step in kept:
                        pc, op, arg, value, parents = graph[step]
                        links = tuple(s if s in kept else None for s in parents)
                        expected.append((step, pc, op, arg, value, links))
                    why = vm.why(**{selector: key}, max_nodes=cap)
                    self.assertEqual(why.value, graph[root][3])
                    self.assertEqual(why.root, root if root in kept else None)
                    self.assertIs(why.complete, len(kept) == len(full))
                    self.assertIsInstance(why.nodes, tuple)
                    self.assertEqual([(n.step, n.pc, n.op, n.arg, n.value, n.parents)
                                      for n in why.nodes], expected)
        self.assertEqual(save_session(vm), before)

    def test_inlined_function_operands(self):
        vm = Machine(compile_source("fn f(x)=x+x; print f(f(1))+f(9);"), history=64)
        vm.run()
        self.check_queries(vm)

    def test_shared_dependencies_equal_outputs_and_eviction(self):
        source = """
            input n;
            let x = (1 + 2) * 2;
            while n > 0 { x = x + x; print x; n = n - 1; }
            print x + 0;
            print n && (1 / n);
        """
        for optimized in (False, True):
            program = compile_source(source, optimize=optimized)
            for history in (0, 1, 8, 32, 128):
                vm = Machine(program, inputs={"n": 3}, history=history)
                self.assertEqual(vm.run().output, (12, 24, 48, 48, 0))
                self.check_queries(vm)

    def test_shadowed_slots_before_and_after_replay(self):
        program = compile_source("input x;\n{ let x = x - 1;\n print x; }\nprint x;")
        vm = Machine(program, inputs={"x": 7}, history=10)
        vm.add_breakpoint(3)
        self.assertEqual(vm.resume(), "breakpoint")
        self.check_queries(vm)
        self.assertEqual(vm.run().output, (6, 7))
        vm.back()  # Undo HALT and the second print. Its operand is live again.
        vm.back()
        restored = restore_session(save_session(vm))
        self.check_queries(restored)
        self.assertEqual(restored.run().output, (6, 7))
        self.assertGreater(restored.spent, restored.steps)
        self.check_queries(restored)

    def test_stack_carried_across_backedges(self):
        program = assemble("""
            .slot n
            INPUT 0
            PUSH 100
            PUSH 1
        head:
            LOAD 0
            JZ done
            LOAD 0
            MUL
            LOAD 0
            PUSH 1
            SUB
            STORE 0
            JUMP head
        done:
            SUB
            PRINT
            HALT
        """)
        for history in (9, 64):
            vm = Machine(program, inputs={"n": 3}, history=history)
            for event in vm.trace():
                if event.op in {"JZ", "SUB", "PRINT"}:
                    self.check_queries(vm)
            self.assertEqual(vm.output, (94,))


if __name__ == "__main__":
    unittest.main()
