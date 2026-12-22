"""Direct control dependence on paths to HALT, including ambiguous outcomes."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import chalkstep as c
from chalkstep.__main__ import main
from chalkstep.guards import render_guards


ROOT = Path(__file__).resolve().parents[1]
EITHER = ROOT / "examples/either.csa"
CHOICE = c.assemble(EITHER.read_text(encoding="utf-8"))


class GuardTests(unittest.TestCase):
    def test_structural_routes_and_actual_inputs(self):
        with patch.object(c.Machine,"_advance",side_effect=AssertionError("executed code")):
            facts = c.FlowGraph(CHOICE).guards(9,branch=3)
        self.assertEqual(facts["entry"], "sometimes")
        self.assertEqual([r["pc"] for r in facts["guards"]],[3,5])
        self.assertEqual(facts["selected"]["nonzero"],"sometimes")
        self.assertEqual(facts["selected"]["guaranteed_by"],"zero")
        self.assertEqual(facts["paths"]["zero"],{"visit":[3,7,8,9,10],"avoid":None})
        self.assertEqual(facts["paths"]["nonzero"],{"visit":[3,4,5,7,8,9,10],
                                                        "avoid":[3,4,5,6,10]})
        for a,b in ((0,0),(0,1),(1,0),(1,1)):
            vm = c.Machine(CHOICE,inputs={"first":a,"second":b})
            trace = [e.pc for e in vm.trace()]
            side = "zero" if not a else "nonzero"
            path = "visit" if not a or not b else "avoid"
            self.assertEqual(trace[3:],facts["paths"][side][path])

    def test_no_exit_is_not_a_guarantee(self):
        program = c.assemble("PUSH 0\nJZ stuck\nHALT\nstuck:\nJUMP stuck")
        facts = c.FlowGraph(program).guards(3,branch=1)
        self.assertEqual(facts["entry"],"never")
        self.assertEqual(facts["selected"]["zero"],"no-exit")
        self.assertEqual(facts["selected"]["nonzero"],"never")
        self.assertEqual(facts["guards"],[])
        self.assertEqual(facts["paths"]["zero"],{"visit":None,"avoid":None})
        self.assertEqual(facts["paths"]["nonzero"]["avoid"],[1,2])
        self.assertEqual(c.FlowGraph(program).guards(2)["guards"],[])

    def test_repeated_branch_counts_only_future_visits(self):
        program = c.compile_source("input n;while n {n=n-1;} print n;")
        pc, = [k for k,op in enumerate(program.code) if op.op=="JZ"]
        facts = c.FlowGraph(program).guards(pc,branch=pc)
        self.assertEqual(facts["selected"]["guaranteed_by"],"nonzero")
        self.assertEqual(facts["paths"]["nonzero"]["visit"].count(pc),2)
        self.assertEqual(facts["paths"]["zero"]["avoid"].count(pc),1)
        self.assertEqual(facts["entry"],"always")

    def test_two_halts_and_identical_successors(self):
        split = c.assemble("PUSH 1\nJZ left\nHALT\nleft:\nHALT")
        for target,choice in ((2,"nonzero"),(3,"zero")):
            facts = c.FlowGraph(split).guards(target,branch=1)
            self.assertEqual(facts["selected"]["guaranteed_by"],choice)
            self.assertEqual(facts["paths"][choice]["visit"],[1,target])
        same = c.assemble("PUSH 0\nJZ end\nend:\nHALT")
        facts = c.FlowGraph(same).guards(2,branch=1)
        self.assertEqual(facts["paths"]["zero"],facts["paths"]["nonzero"])
        self.assertEqual(facts["guards"],[])
        self.assertIsNone(facts["selected"]["guaranteed_by"])

    def test_long_nonrecursive_path_and_output_bound(self):
        program = c.assemble("PUSH 1\nJZ done\n"+"MARK\n"*9000+"done:\nHALT")
        graph = c.FlowGraph(program)
        facts = graph.guards(8700,branch=1)
        self.assertEqual(len(facts["paths"]["nonzero"]["visit"]),9002)
        self.assertLess(len(render_guards(facts)),600)
        self.assertIn("...",render_guards(facts))
        for target in (True,1.0,-1,len(program.code)):
            with self.assertRaises(ValueError):
                graph.guards(target)
        for branch in (True,1.0,-1,0,len(program.code)):
            with self.assertRaises(ValueError):
                graph.guards(1,branch=branch)

    def test_cli_and_round_trip(self):
        options = ["explain",str(EITHER),"9","--asm"]
        for flags, status in [(["--branch","3","--json"],0),(["--guards"],0),(["--branch","0"],2)]:
            out,err = StringIO(),StringIO()
            with redirect_stdout(out),redirect_stderr(err):
                self.assertEqual(main([*options,*flags]),status)
            if status:
                self.assertIn("JZ",err.getvalue())
            elif "--json" in flags:
                facts = c.FlowGraph(c.unpack(c.pack(CHOICE))).guards(9,branch=3)
                self.assertEqual(json.loads(out.getvalue()),facts)
            else:
                self.assertIn("Direct guards  2",out.getvalue())
