"""Exact, hand-computed control-flow and producer sets."""
from pathlib import Path
import json
import subprocess
import sys
import unittest

from chalkstep import (
    Edge, FlowGraph, Instruction, Program, Span, assemble, compile_source,
)

ROOT = Path(__file__).resolve().parents[1]


class FlowTests(unittest.TestCase):
    def test_join_operands_and_graph_ranges(self):
        graph = FlowGraph(assemble((ROOT / "examples/join.csa").read_text(encoding="utf-8")))
        self.assertEqual([(b.start, b.end) for b in graph.blocks], [(0,5), (5,7), (7,8), (8,12)])
        self.assertEqual(graph.blocks[0].successors, (Edge("nonzero", 5), Edge("zero", 7)))
        self.assertEqual(graph.predecessors[8], (6, 7))
        fact = graph.explain(9)
        self.assertEqual(fact["operands"], [[5, 7], [8]])
        self.assertEqual((fact["before"], fact["after"]), (2, 1))
        self.assertEqual(fact["initialized"], [0])
        self.assertEqual(graph.explain(3)["writers"], [1])
        self.assertEqual(graph.explain(10)["operands"], [[9]])
        self.assertEqual(graph.cycles, ())
        self.assertIn("B0 -> B7", graph.dot())
        self.assertIn("Operand 1 can come from", graph.describe(9))
        for bad in (False, -1, 12, 2.0):
            with self.assertRaises(ValueError):
                graph.explain(bad)

    def test_loop_reaches_prior_and_backedge_definitions(self):
        program = compile_source((ROOT / "examples/gcd.chalk").read_text(encoding="utf-8"))
        graph = FlowGraph(program)
        self.assertEqual(graph.cycles, ((6, 11),))
        self.assertEqual(graph.explain(7)["writers"], [5, 21])
        self.assertEqual(graph.explain(12)["writers"], [2, 18])
        self.assertEqual(graph.explain(14)["operands"], [[12], [13]])
        self.assertEqual(graph.explain(20)["writers"], [15])
        self.assertEqual(graph.explain(21)["operands"], [[20]])
        self.assertEqual(graph.explain(25)["initialized"], [0, 1])
        self.assertEqual([b["cyclic"] for b in graph.report()["blocks"]],
                         [False, True, True, False])

    def test_stack_value_carried_around_backedge(self):
        # The SUB result can feed the next invocation of SUB.
        graph = FlowGraph(assemble("""PUSH 99
again:
PUSH 1
SUB
PUSH 1
JZ again
PRINT
HALT
"""))
        self.assertEqual(graph.cycles, ((1,),))
        self.assertEqual(graph.explain(2)["operands"], [[0, 2], [1]])
        self.assertEqual(graph.explain(5)["operands"], [[2]])

    def test_identical_conditional_destinations(self):
        graph = FlowGraph(assemble("PUSH 0\nJZ exit\nexit:\nHALT"))
        self.assertEqual(graph.proof.successors[1], (2,))
        self.assertEqual(graph.blocks[0].successors, (Edge("nonzero", 2), Edge("zero", 2)))

    def test_no_recursive_graph_walks(self):
        span = Span(0, 0)
        chain = tuple(Instruction("JUMP", i + 1, span) for i in range(1, 5000))
        code = (Instruction("PUSH", 7, span), *chain, Instruction("PRINT", None, span),
                Instruction("HALT", None, span))
        graph = FlowGraph(Program("", code, ()))
        self.assertEqual(graph.cycles, ())
        self.assertEqual(len(graph.blocks), 5000)
        self.assertEqual(graph.explain(5000)["operands"], [[0]])

    def test_cli_does_not_execute(self):
        def command(*args, status=0):
            proc = subprocess.run([sys.executable, "-m", "chalkstep", *args],
                                  text=True, capture_output=True, input="", cwd=ROOT, timeout=15)
            self.assertEqual(proc.returncode, status, proc.stderr)
            return proc
        listing = command("graph", "examples/fault.chalk", "--dot")
        self.assertIn("digraph Chalkstep", listing.stdout)
        self.assertIn("DIV", listing.stdout)
        fact = command("explain", "examples/gcd.chalk", "7", "--json")
        self.assertEqual(json.loads(fact.stdout)["writers"], [5, 21])
        invalid = command("explain", "examples/gcd.chalk", "-1", status=2)
        self.assertIn("0..32", invalid.stderr)
