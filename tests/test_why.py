"""Read-only explanations at stops, partial histories and runtime faults."""
from io import StringIO
import json
from pathlib import Path
import unittest

from chalkstep import (
    ChalkError, Machine, Origin, Provenance, compile_source, restore_session, save_session,
)
from chalkstep.debugger import debug_session


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def machine(source, **kwargs):
    return Machine(compile_source(source), history=kwargs.pop("history", 128), **kwargs)


class WhyTests(unittest.TestCase):
    def test_euclid_shared_inputs_repeated_pc_and_spans(self):
        src = (EXAMPLES / "gcd.chalk").read_text(encoding="utf-8")
        vm = machine(src)
        vm.watch("remainder")
        self.assertEqual(vm.resume(), "watchpoint")
        before, change = save_session(vm), vm.last_watch
        p = vm.why(name="remainder")
        self.assertIsInstance(p, Provenance)
        self.assertEqual(p, vm.why(slot=2))
        self.assertEqual((p.root, p.value, p.complete), (16, 147, True))
        self.assertEqual([n.step for n in p.nodes], [2, 3, 5, 6, 13, 14, 15, 16])
        node = p.nodes[-2]
        self.assertIsInstance(node, Origin)
        self.assertEqual((node.parents, node.operands), ((13, 14), (1071, 462)))
        self.assertEqual((node.line, node.column), (5, 23))
        self.assertEqual(src[node.span.start:node.span.end], "%")
        self.assertEqual(json.loads(json.dumps(p.report()))["nodes"][-2]["parents"], [13, 14])
        self.assertEqual(save_session(vm), before)
        self.assertIs(vm.last_watch, change)
        vm.unwatch("remainder")
        vm.run()
        answer = vm.why(output=1)
        self.assertEqual(answer.value, 21)
        self.assertEqual(answer.root, 73)
        self.assertEqual([(n.step, n.value) for n in answer.nodes if n.pc == 14],
                         [(15, 147), (33, 21)])
        self.assertEqual(len(answer.nodes), 22)
        self.assertEqual(restore_session(save_session(vm)).why(output=1), answer)

    def test_inspect_fault_operands_without_reexecution(self):
        vm = machine("let n=4; print 10/(n-4);")
        with self.assertRaises(ChalkError):
            vm.run()
        before = save_session(vm)
        self.assertEqual(vm.why(stack=0).value, 10)
        p = vm.why(stack=1)
        self.assertEqual(p.nodes[-1].operands, (4, 4))
        self.assertEqual(p.nodes[-1].op, "SUB")
        self.assertEqual(p.value, 0)
        self.assertTrue(p.complete)
        self.assertEqual(save_session(vm), before)
        self.assertEqual(vm.instruction.op, "DIV")
        vm.back()
        self.assertEqual(vm.why(stack=1).value, 4)
        self.assertEqual(vm.why(stack=2).value, 4)

    def test_budget_and_condition_stops_do_not_change(self):
        vm = machine("let x=7;\nprint x;", limit=4)
        vm.add_breakpoint(2, condition="x/0")
        self.assertEqual(vm.resume(), "condition-error")
        error = vm.last_condition_error
        before = save_session(vm)
        self.assertEqual(vm.why(name="x").value, 7)
        self.assertIs(error, vm.last_condition_error)
        self.assertEqual(save_session(vm), before)
        with self.assertRaisesRegex(ChalkError, "limit"):
            vm.resume()
        self.assertTrue(vm.why(name="x").complete)
        self.assertEqual(vm.spent, vm.limit)

    def test_partial_results_are_explicit(self):
        for history in (0, 1, 2, 3, 4):
            vm = machine("print 6;", history=history)
            vm.run()
            p = vm.why(output=1)
            self.assertEqual(p.value, 6)
            self.assertEqual(p.complete, history >= 3)
            self.assertEqual(p.root, 3 if history >= 2 else None)
            self.assertEqual(p.truncated_by, "history" if history < 3 else None)
            if history == 2:
                self.assertEqual(p.nodes[0].parents, (None,))
                self.assertIn("? (6)", p.render())
        limited = vm.why(output=1, max_nodes=1)
        self.assertEqual((limited.truncated_by, limited.value), ("max_nodes", 6))
        self.assertEqual(vm.why(output=1, max_nodes=2), p)

    def test_deep_origin_is_iterative_and_bounded(self):
        vm = machine("let n=2000; while n { n=n-1; } print n;", history=65536)
        vm.run()
        why = vm.why(output=1, max_nodes=1024)
        self.assertEqual(len(why.nodes), 1024)
        self.assertEqual(why.truncated_by, "max_nodes")
        self.assertEqual(why.nodes[-1].value, 0)
        self.assertEqual(vm.why(name="n").nodes[-1].op, "STORE")
        self.assertEqual(len(vm.why(name="n").nodes), 64)

    def test_invalid_targets_do_not_mutate(self):
        vm = machine("let x=1; {let x=2;} print x;")
        vm.run()
        before = save_session(vm)
        for args in ({}, {"slot": 1}, {"name": "x", "slot": 0}, {"name": "no"},
                     {"name": 1}, {"slot": False}, {"slot": -1}, {"slot": 2},
                     {"output": 0}, {"output": True}, {"output": 2}, {"stack": 0},
                     {"stack": -1}, {"stack": False}, {"slot": 0, "max_nodes": True},
                     {"slot": 0, "max_nodes": 0}, {"slot": 0, "max_nodes": 1025}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                vm.why(**args)
        self.assertEqual(save_session(vm), before)

    def test_debugger_streams_and_fault_status(self):
        vm = machine("let n=0; print 3; print 1/n;")
        actions = StringIO("continue\nwhy n\nwhy slot 0\nwhy stack 1\nwhy output 1\n"
                           "why output 0\nwhy slot -1\nwhy\nwhy stack 4\nquit\n")
        out, err = StringIO(), StringIO()
        self.assertEqual(debug_session(vm, actions, out, err), 1)
        self.assertEqual(out.getvalue(), "3\n")
        self.assertEqual(err.getvalue().count("n (slot 0) = 0"), 2)
        self.assertIn("stack 1 = 0", err.getvalue())
        self.assertIn("output 1 = 3", err.getvalue())
        self.assertIn("one-based", err.getvalue())
        self.assertIn("nonnegative index", err.getvalue())
        self.assertIn("use why NAME", err.getvalue())
        self.assertIn("from the bottom", err.getvalue())
