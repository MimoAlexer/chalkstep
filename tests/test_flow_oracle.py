"""Compare static operand origins and reaching writes with committed VM traces.

Record the PC of each pushed value in a parallel stack, even if two values
happen to be equal. No verifier stack effects or control-flow facts are used.
"""
from itertools import product
import unittest

from chalkstep import Machine, assemble, compile_source


BINARY = set("ADD SUB MUL DIV MOD EQ NE LT LE GT GE".split())
UNARY = {"NEG", "BOOL", "NOT"}
POPS = {"STORE", "JZ", "PRINT", "ASSERT"}
PRODUCERS = BINARY | UNARY | {"LOAD", "PUSH"}


def arity(op):
    if op in BINARY:
        return 2
    if op in UNARY | POPS:
        return 1
    if op in {"INPUT", "PUSH", "LOAD", "MARK", "SITE", "HALT", "CLEAR", "JUMP"}:
        return 0
    raise AssertionError(f"unclassified opcode {op}")


def observed(program, rows):
    """Collect direct producer and most recent writer PCs for each consumer."""
    operands = [[set() for _ in range(arity(ins.op))] for ins in program.code]
    writers = [set() for _ in program.code]
    visited = set()
    for row in rows:
        stack = []
        slots = {}
        for event in Machine(program, inputs=row).trace():
            pc, op, slot = event.pc, event.op, event.arg
            visited.add(pc)
            count = arity(op)
            if len(stack) != len(event.before) or count > len(stack):
                raise AssertionError(f"invalid incoming stack at pc {pc} for {row}")
            # The left operand is deeper. Pop from right to left, but report
            # origin groups in the consumer's left-to-right operand order.
            for group in reversed(operands[pc]):
                group.add(stack.pop())
            if op in PRODUCERS:
                stack.append(pc)
            if op == "LOAD":
                writers[pc].add(slots[slot])
            elif op in {"STORE", "INPUT"}:
                slots[slot] = pc
            elif op == "CLEAR":
                slots.pop(slot, None)
            if len(stack) != len(event.after):
                raise AssertionError(f"invalid outgoing stack at pc {pc} for {row}")
    return operands, writers, visited


class FlowTraceOracle(unittest.TestCase):
    def check_traces(self, program, rows, *, exact):
        from chalkstep import FlowGraph

        operands, writers, visited = observed(program, rows)
        graph = FlowGraph(program)
        if exact:
            self.assertEqual(visited, set(range(len(program.code))))
        for pc, ins in enumerate(program.code):
            with self.subTest(pc=pc, op=ins.op):
                facts = graph.explain(pc)
                groups = facts["operands"]
                self.assertIsInstance(groups, list)
                self.assertEqual(len(groups), arity(ins.op))
                for actual, possible in zip(operands[pc], groups):
                    self.assertIsInstance(possible, list)
                    self.assertTrue(possible)
                    self.assertEqual(len(possible), len(set(possible)))
                    for origin in possible:
                        self.assertIs(type(origin), int)
                        self.assertIn(origin, range(len(program.code)))
                        self.assertIn(program.code[origin].op, PRODUCERS)
                    self.assertLessEqual(actual, set(possible))
                    if exact:
                        self.assertCountEqual(possible, actual)

                possible = facts["writers"]
                self.assertEqual(possible, sorted(set(possible)))
                if ins.op != "LOAD":
                    self.assertEqual(possible, [])
                else:
                    self.assertTrue(possible)
                    for origin in possible:
                        self.assertIs(type(origin), int)
                        self.assertIn(origin, range(len(program.code)))
                        self.assertIn(program.code[origin].op, {"STORE", "INPUT"})
                        self.assertEqual(program.code[origin].arg, ins.arg)
                self.assertLessEqual(writers[pc], set(possible))
                if exact:
                    self.assertEqual(possible, sorted(writers[pc]))
        return graph

    def test_inlined_function_sites_and_parameter_reuse(self):
        from chalkstep import compile_source

        source = "fn f(x)=x*x; input n; print f(n)+f(n+1);"
        self.check_traces(compile_source(source), [{"n": 8}], exact=True)

    def test_equal_values_and_independent_operand_joins(self):
        # The initial assignment is overwritten on both paths. Both later
        # writes must be included even though all three write the same value.
        program = compile_source("""
            input selector;
            input a;
            input b;
            let x = 7;
            if selector { x = 7; } else { x = 7; }
            print (a && x) - (b || x);
            print x;
        """)
        rows = ({"selector": s, "a": a, "b": b}
                for s, a, b in product((0, 1), repeat=3))
        self.check_traces(program, rows, exact=True)

    def test_nested_loops_shadowing_and_short_circuit(self):
        # Re-enter the shadow's initializer on each inner iteration. Its
        # LOAD must read the outer slot, including after CLEAR of the local.
        program = compile_source("""
            input n;
            input state;
            assert n >= 0;
            let total = 0;
            while n > 0 {
                let count = 2;
                while count > 0 {
                    let state = state + n - count;
                    if state < 0 || (state != 0 && n % state == 0) {
                        total = total + state;
                    } else {
                        total = total - state;
                    }
                    count = count - 1;
                }
                state = state + 1;
                n = n - 1;
            }
            print -total * 2;
            print !state;
        """)
        rows = ({"n": n, "state": value} for n, value in product(range(5), range(-4, 5)))
        self.check_traces(program, rows, exact=False)

    def test_carried_stack_through_a_loop_join(self):
        # Keep a base and an accumulator on the stack across iterations.
        # The low bit of mask picks ADD or SUB. Three iterations and every
        # three-bit mask cover all operation-to-operation transitions.
        program = assemble("""
            .slot n
            .slot mask
            INPUT 0
            INPUT 1
            PUSH 100
            PUSH 0
        head:
            LOAD 0
            JZ done
            LOAD 1
            PUSH 2
            MOD
            JZ minus
            LOAD 0
            ADD
            JUMP advance
        minus:
            LOAD 0
            SUB
        advance:
            LOAD 1
            PUSH 2
            DIV
            STORE 1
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
        rows = ({"n": n, "mask": bits} for n, bits in product(range(4), range(8)))
        graph = self.check_traces(program, rows, exact=True)
        # The final subtraction consumes the untouched base on the left,
        # and either the initial zero or one of two loop results on the right.
        left, right = graph.explain(len(program.code) - 3)["operands"]
        self.assertEqual(left, [2])
        self.assertCountEqual(right, [3, 11, 14])

    def test_structural_edges_include_unexecuted_arm(self):
        # A concrete trace gives a lower bound. A structural analysis must
        # include the assignment and literal behind the constant-false guard.
        program = assemble("""
            .slot x
            INPUT 0
            PUSH 0
            JZ skipped
            PUSH 8
            STORE 0
            PUSH 9
            JUMP join
        skipped:
            PUSH 10
        join:
            LOAD 0
            SUB
            PRINT
            HALT
        """)
        graph = self.check_traces(program, [{"x": -5}, {"x": 0}], exact=False)
        self.assertEqual(graph.explain(8)["writers"], [0, 4])
        left, right = graph.explain(9)["operands"]
        self.assertCountEqual(left, [5, 7])
        self.assertEqual(right, [8])


if __name__ == "__main__":
    unittest.main()
