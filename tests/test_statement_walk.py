"""Check the learner's transitions between grouped and instruction views."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import unittest

import chalkstep as c
from chalkstep.__main__ import main
from chalkstep.statementwalk import render_statements


ROOT = Path(__file__).resolve().parents[1]
GCD = ROOT / "examples/gcd.chalk"


class StatementWalkTests(unittest.TestCase):
    def test_documented_visit_and_step_transition(self):
        program = c.compile_source(GCD.read_text(encoding="utf-8"))
        page = c.statement_walk(program, start=4, count=3)
        self.assertEqual(page["unit"], "statement")
        self.assertEqual((page["next_statement"],page["next_step"],page["steps"]), (7,25,24))
        self.assertEqual([(r["first_step"],r["last_step"]) for r in page["rows"]],
                         [(12,16),(17,19),(20,24)])
        self.assertEqual(page["rows"][0]["writes"][0]["new"], 147)
        self.assertIsNone(page["rows"][-1]["writes"][1]["new"])
        self.assertIn("continue with --start 7", render_statements(page))
        group = c.statement_walk(program, start=8, count=1)["rows"][0]
        self.assertEqual((group["first_step"],group["last_step"],group["peak_stack"]), (30,34,2))
        self.assertEqual(c.walk(program,start=30,count=5)["rows"][3]["after"], [21])
        full = c.statement_walk(program)
        self.assertEqual((full["visits"],full["steps"],full["status"]), (17,74,"halt"))
        self.assertEqual(full["rows"][-2]["assertions"], 1)
        self.assertEqual(full["rows"][-1]["prints"], [21])
        self.assertIsNone(full["next_step"])

    def test_arbitrarily_long_visit_stays_bounded(self):
        program = c.assemble("start:\nSITE\nPUSH 7\nPRINT\nPUSH 1\nJZ done\nJUMP start\ndone:\nHALT")
        page = c.statement_walk(program, limit=6000)
        visit, = page["rows"]
        self.assertEqual((page["visits"],page["steps"],page["status"]), (1,6000,"fault"))
        self.assertEqual((visit["branch_count"],visit["print_count"],visit["call_count"]),
                         (1000,1000,1000))
        for key in ("branches","prints","calls"):
            self.assertEqual(len(visit[key]),4)
        self.assertTrue(visit["partial"])
        self.assertFalse(visit["marked"])
        self.assertLess(len(json.dumps(visit)), 2000)
        self.assertIn("996 more prints", render_statements(page))
        self.assertEqual(page["fault"]["step"], 6001)

    def test_untouched_missing_row_and_budget_boundaries(self):
        program = c.compile_source("print 3;\nprint 5;")
        first = c.statement_walk(program, limit=3, count=1)
        self.assertEqual((first["status"], first["next_step"]), ("more", 4))
        failed = c.statement_walk(program, start=2, limit=3)
        self.assertEqual((failed["status"], failed["rows"], failed["visits"]), ("fault",[],1))
        self.assertEqual(failed["fault"]["op"], "MARK")
        before = c.statement_walk(program, output_limit=1, start=50)
        self.assertEqual((before["rows"],before["output_count"],before["steps"]), ([],1,5))
        self.assertEqual(before["fault"]["stack"],[5])
        self.assertIn("[5] unchanged",render_statements(before))
        for options in ({"start":0}, {"count":True}, {"start":1.5}, {"count":257}):
            with self.assertRaises(ValueError):
                c.statement_walk(program,**options)

    def test_terminal_only_and_nested_calls(self):
        empty = c.statement_walk(c.compile_source(""))
        self.assertFalse(empty["rows"][0]["marked"])
        self.assertEqual(empty["rows"][0]["last_step"], 1)
        program = c.compile_source("fn f(n)=n+1; fn g(n)=f(n); print g(7);")
        visit, = c.statement_walk(program)["rows"]
        self.assertEqual([c["name"] for c in visit["calls"]], ["g","f"])
        self.assertTrue(all(w["old"] is None and w["new"] is None and w["count"] == 2
                            for w in visit["writes"]))
        self.assertEqual(visit["prints"], [8])

    def test_cli_json_text_and_failure(self):
        for flags, status in [(["--json"],0), ([],0), (["--limit","10"],1)]:
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(main(["walk",str(GCD),"--statements","--start","4",
                                       "--count","3",*flags]), status)
            self.assertEqual(err.getvalue(), "")
            if flags == ["--json"]:
                self.assertEqual(json.loads(out.getvalue())["next_statement"],7)
            elif status:
                self.assertIn("instruction limit 10 reached",out.getvalue())
            else:
                self.assertIn("remainder[2] 147 -> unset",out.getvalue())
