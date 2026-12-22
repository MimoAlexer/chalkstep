"""Compare backward routing with an offline forward trace scan."""
from io import StringIO
import json
from pathlib import Path
import unittest

import chalkstep as c
from chalkstep.debugger import debug_session
from chalkstep.guards import render_routes


ROOT = Path(__file__).resolve().parents[1]
GCD = c.compile_source((ROOT / "examples/gcd.chalk").read_text(encoding="utf-8"))


class RouteTests(unittest.TestCase):
    def test_doc_script_and_charged_position(self):
        vm = c.Machine(GCD,history=100)
        script = (ROOT / "examples/routes.txt").read_text(encoding="utf-8")
        out,err = StringIO(),StringIO()
        self.assertEqual(debug_session(vm,StringIO(script),out,err),0)
        self.assertEqual(out.getvalue(),"21\n")
        self.assertEqual((vm.steps,vm.spent),(65,74))
        self.assertIn("Retained visits  3  #15, #33, #51",err.getvalue())
        self.assertIn("zero -> pc=24  bypassed  (HALT paths never)",err.getvalue())
        self.assertIn("zero -> pc=24  pending  (HALT paths never)",err.getvalue())
        report = c.FlowGraph(GCD).routes(vm,14,count=2)
        self.assertEqual(report["target_steps"],[33,51])
        self.assertEqual(report["target_count"],3)
        self.assertEqual(report["decision_count"],4)
        self.assertEqual([r["next_visit"] for r in report["decisions"]],[51,None])

    def test_control_history_across_caps_and_all_pcs(self):
        graph = c.FlowGraph(GCD)
        trace = list(c.Machine(GCD).trace())
        for cap in (0,8,37,100):
            vm = c.Machine(GCD,history=cap)
            for stop in (0,11,14,33,51,65,74):
                vm.seek(stop+1)
                active = trace[max(0,stop-cap):stop]
                before = c.save_session(vm)
                for pc in range(len(GCD.code)):
                    report = graph.routes(vm,pc,count=3)
                    self.assertEqual(report["from_entry"],cap>=stop)
                    self.assertEqual(report["history_start"],active[0].step if active else None)
                    visits = [r.step for r in active if r.pc==pc]
                    self.assertEqual(report["target_steps"],visits[-3:])
                    self.assertEqual(report["target_count"],len(visits))
                    guards = {r["pc"]:r for r in graph.guards(pc)["guards"]}
                    decisions = [r for r in active if r.pc in guards]
                    self.assertEqual(report["decision_count"],len(decisions))
                    for event,row in zip(decisions[-3:],report["decisions"],strict=True):
                        self.assertEqual(row["decision"]["step"],event.step)
                        following = next((step for step in visits if step>event.step),None)
                        self.assertEqual(row["next_visit"],following)
                        expected = "visited" if following else "bypassed" if stop==74 else "pending"
                        self.assertEqual(row["status"],expected)
                self.assertEqual(c.save_session(vm),before)

    def test_guard_can_be_its_own_target(self):
        vm = c.Machine(GCD,history=128)
        vm.run()
        report = c.FlowGraph(GCD).routes(vm,10)
        self.assertEqual([r["next_visit"] for r in report["decisions"]],[29,47,65,None])
        self.assertEqual(report["target_steps"],[11,29,47,65])
        self.assertEqual(report,json.loads(json.dumps(report)))

    def test_fault_and_breakpoint_before_target(self):
        src = "input n; if n {print 2/(n-1);}"
        program = c.compile_source(src)
        graph = c.FlowGraph(program)
        div, = [pc for pc,ins in enumerate(program.code) if ins.op=="DIV"]
        vm = c.Machine(program,history=32,inputs={"n":1})
        vm.add_pc_breakpoint(div)
        self.assertEqual(vm.resume(),"breakpoint")
        pending = graph.routes(vm,div)
        with self.assertRaises(c.ChalkError):
            vm.resume()
        self.assertEqual(graph.routes(vm,div),pending)
        self.assertEqual(pending["decisions"][0]["status"],"pending")
        for n,wanted in ((0,"bypassed"),(2,"visited")):
            vm.restart(inputs={"n":n})
            vm.run()
            self.assertEqual(graph.routes(vm,div)["decisions"][0]["status"],wanted)

    def test_cap_does_not_imply_no_earlier_visits(self):
        vm = c.Machine(GCD,history=5)
        vm.run()
        report = c.FlowGraph(GCD).routes(vm,14)
        self.assertFalse(report["from_entry"])
        self.assertEqual(report["target_count"],0)
        self.assertIn("Earlier history is unavailable",render_routes(report))
        graph = c.FlowGraph(GCD)
        for bad in (True,0,65,2.0):
            with self.assertRaises(ValueError):
                graph.routes(vm,14,count=bad)
        other = c.Machine(c.loads(c.dumps(GCD)),history=5)
        with self.assertRaises(ValueError):
            graph.routes(other,14)
        with self.assertRaises(ValueError):
            graph.routes(vm,-1)
