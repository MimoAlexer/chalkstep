"""Dynamic branch explanations link back to actual values on this timeline."""
from io import StringIO
import json
from pathlib import Path
import unittest

from chalkstep import ChalkError, Machine, compile_source, restore_session, save_session
from chalkstep.debugger import debug_session

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def build(name, **options):
    source = (EXAMPLES / (name + ".chalk")).read_text(encoding="utf-8")
    return Machine(compile_source(source), **options)


class DecisionTests(unittest.TestCase):
    def test_threshold_both_decisions_and_explanation(self):
        vm = build("buggy_award", inputs={"score": 75, "completed": 1}, history=100)
        self.assertEqual(vm.run_to_branch(), "branch")
        self.assertEqual(vm.pc, 10)
        self.assertEqual(vm.run_to_branch(), "branch")
        self.assertEqual(vm.pc, 20)
        self.assertEqual(vm.run_to_branch(), "halt")
        self.assertEqual(vm.output, (0,))
        before = save_session(vm)
        a, b = vm.decisions()
        self.assertEqual(vm.decisions(1), (b,))
        self.assertEqual((a.step, a.pc, a.line, a.column, a.value, a.next_pc), (10, 9, 5, 14, 1, 10))
        self.assertEqual((b.step, b.pc, b.line, b.column, b.value, b.next_pc), (16, 16, 5, 1, 0, 20))
        self.assertEqual((a.outcome, b.outcome), ("nonzero", "zero"))
        self.assertEqual(json.loads(json.dumps(b.report()))["nonzero_pc"], 17)
        p = vm.why(branch=b.step)
        self.assertTrue(p.complete)
        self.assertEqual([n.step for n in p.nodes], [2, 11, 12, 13, 14, 16])
        self.assertEqual([n.op for n in p.nodes], ["INPUT", "LOAD", "PUSH", "GT", "BOOL", "JZ"])
        self.assertEqual(p.nodes[3].operands, (75, 75))
        self.assertEqual(p.nodes[-1].parents, (14,))
        self.assertEqual([n.step for n in vm.why(branch=10).nodes], [4, 9, 10])
        self.assertEqual(save_session(vm), before)
        restored = restore_session(before)
        self.assertEqual(restored.decisions(), vm.decisions())
        self.assertEqual(restored.why(branch=16), p)

    def test_short_circuit_unexecuted_operand_is_absent(self):
        vm = build("award", inputs={"score": 100, "completed": 0}, history=100)
        vm.run()
        self.assertEqual([d.step for d in vm.decisions()], [10, 12])
        self.assertEqual([n.op for n in vm.why(branch=12).nodes], ["PUSH", "JZ"])
        self.assertEqual([n.op for n in vm.why(branch=10).nodes], ["INPUT", "LOAD", "JZ"])

    def test_unequal_values_same_successor(self):
        program = compile_source("input x; if x {}")
        for value in (0, 1, -7, -(2**63)):
            vm = Machine(program, inputs={"x": value}, history=32)
            self.assertEqual(vm.run_to_branch(), "branch")
            decision, = vm.decisions()
            self.assertEqual(decision.zero_pc, decision.nonzero_pc)
            self.assertEqual(decision.next_pc, vm.pc)
            self.assertEqual(decision.value, value)
            self.assertEqual(decision.outcome, "zero" if value == 0 else "nonzero")
            self.assertEqual(vm.why(branch=decision.step).value, value)

    def test_retention_and_reexecution(self):
        vm = build("gcd", history=3)
        vm.run_to_branch()
        row, = vm.decisions()
        self.assertEqual(vm.why(branch=row.step).truncated_by, "history")
        vm.back()
        self.assertFalse(vm.decisions())
        with self.assertRaises(ValueError):
            vm.why(branch=row.step)
        self.assertEqual(vm.run_to_branch(), "branch")
        self.assertEqual(vm.decisions(), (row,))
        self.assertEqual(vm.spent, vm.steps + 1)
        self.assertEqual(vm.why(branch=row.step, max_nodes=1).truncated_by, "max_nodes")
        vm.run()
        self.assertEqual(vm.decisions(), ())
        with self.assertRaises(ValueError):
            vm.why(branch=row.step)
        vm.restart()
        self.assertEqual(vm.decisions(), ())

    def test_breakpoints_conditions_watches_and_faults_take_precedence(self):
        vm = build("gcd", history=50)
        vm.watch("a")
        self.assertEqual(vm.run_to_branch(), "watchpoint")
        vm.add_breakpoint(4, condition="1/0")
        self.assertEqual(vm.run_to_branch(), "condition-error")
        self.assertFalse(vm.decisions())
        self.assertEqual(vm.run_to_branch(), "branch")
        self.assertEqual(vm.decisions()[0].step, 11)
        vm = Machine(compile_source("if 1/0 {}"), history=10)
        with self.assertRaises(ChalkError):
            vm.run_to_branch()
        self.assertFalse(vm.decisions())
        vm = Machine(compile_source("if 1 {}"), history=0)
        self.assertEqual(vm.run_to_branch(), "branch")
        self.assertFalse(vm.decisions())

    def test_invalid_indices_no_motion(self):
        vm = build("gcd", history=100)
        vm.run()
        before = save_session(vm)
        for bad in (0, False, True, -1, 1025, 0.5, "3"):
            with self.assertRaises(ValueError):
                vm.decisions(bad)
        for bad in (0, 1, -1, 1.0, 9999, True, "10"):
            with self.assertRaises(ValueError):
                vm.why(branch=bad)
        with self.assertRaises(ValueError):
            vm.why(branch=11, name="a")
        self.assertEqual(save_session(vm), before)

    def test_debugger_lists_repeated_test_after_loop(self):
        vm = build("gcd", history=200)
        cmd = StringIO("decisions\nuntil-branch\ncontinue\ndecisions 2\nwhy branch 65\n"
                       "why branch 2\ndecisions 0\nquit\n")
        out, err = StringIO(), StringIO()
        self.assertEqual(debug_session(vm, cmd, out, err), 0)
        self.assertEqual(out.getvalue(), "21\n")
        text = err.getvalue()
        self.assertIn("no retained branch decisions", text)
        self.assertIn("#11  pc=10", text)
        self.assertIn("#47  pc=10", text)
        self.assertIn("branch #65 (zero -> pc=24)", text)
        self.assertIn("not a conditional jump", text)
        self.assertIn("positive integer", text)
