"""Feedback follows the grading verdict and never replays a guest."""
from io import StringIO
from contextlib import redirect_stderr, redirect_stdout
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import chalkstep as c
from chalkstep.__main__ import main
from chalkstep.feedback import render_feedback
from chalkstep.lessons import render_suite

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def document(*cases):
    return json.dumps({"format":"chalkstep-tests/2", "cases":cases})


def explain(source, expected, **options):
    text = document({"name":"test", **expected})
    row = c.run_suite(c.compile_source(source), text, explain=True, **options)["cases"][0]
    assert row["status"] == "fail", row
    return row["explanation"]


class FeedbackTests(unittest.TestCase):
    def test_one_pass_award_and_branch(self):
        p = c.compile_source((EXAMPLES / "buggy_award.chalk").read_text(encoding="utf-8"))
        suite = (EXAMPLES / "award.tests.json").read_text(encoding="utf-8")
        ordinary = c.run_suite(p, suite)
        advance = c.Machine._advance
        executed = []
        def count(vm):
            advance(vm)
            executed.append(vm.steps)

        with patch.object(c.Machine, "_advance", count):
            report = c.run_suite(p, suite, explain=True)
        self.assertEqual(len(executed), report["summary"]["steps"])
        self.assertEqual(report["summary"], ordinary["summary"])
        self.assertEqual(report["coverage"], ordinary["coverage"])
        rows = report["cases"]
        self.assertEqual([row["name"] for row in rows if "explanation" in row], ["threshold"])
        point = rows[2]["explanation"]
        self.assertEqual((point["kind"], point["pc"], point["step"], point["op"]),
                         ("print", 22, 19, "PRINT"))
        self.assertEqual((point["line"], point["column"]), (8, 1))
        values = point["values"][0]
        self.assertTrue(values["complete"])
        self.assertEqual([n["step"] for n in values["nodes"]], [6, 7, 18, 19])
        condition = point["last_branch"]
        self.assertEqual(condition["decision"]["step"], 16)
        gt, = [n for n in condition["origin"]["nodes"] if n["op"] == "GT"]
        self.assertEqual((gt["step"], gt["operands"], gt["value"]), (13, (75,75), 0))
        text = render_suite(json.loads(json.dumps(report)))
        self.assertIn("#13  5:23  GT = 0", text)
        self.assertIn("#6  4:15  PUSH 0 = 0", text)
        self.assertIn("#19  8:1  PRINT = 0  <- #18", text)

    def test_verdict_priority_and_operands(self):
        detail = explain("print 0; print 7/0;", {"output":[5,3]})
        self.assertEqual((detail["kind"],detail["op"],detail["step"]), ("fault","DIV",7))
        self.assertFalse(detail["committed"])
        self.assertEqual([v["value"] for v in detail["values"]], [7,0])
        stopped = explain("print 7;", {"output":[7]}, output_limit=0)
        self.assertEqual(stopped["values"][0]["value"], 7)
        self.assertEqual(stopped["step"], 3)
        limit = explain("assert 1;", {"output":[]}, limit=1)
        self.assertEqual((limit["kind"],limit["values"]), ("fault",[]))
        missing = explain("print 1;", {"output":[1, 2]})
        self.assertEqual((missing["kind"],missing["op"],missing["step"]), ("halt","HALT",4))

    def test_binding_and_early_input_error_never_reuse_an_old_value(self):
        cases = document({"name":"old","inputs":{"x":4},"output":[0]},
                         {"name":"input","output":[0]},
                         {"name":"absent","inputs":{"x":1},"output":[1],"bindings":{"missing":0}},
                         {"name":"extra","inputs":{"x":2},"output":[2],"globals":{}})
        rows = c.run_suite(c.compile_source("input x;print x;"), cases, explain=True)["cases"]
        old, stale, missing, extra = [row["explanation"] for row in rows]
        self.assertEqual(old["values"][0]["value"], 4)
        self.assertEqual(stale, {"kind":"input"})
        self.assertEqual(missing["values"], [])
        self.assertEqual((extra["kind"], extra["values"][0]["value"]), ("binding",2))

    def test_partial_histories_and_workbook_agreement(self):
        old = explain("let x=9; let i=200; while i {i=i-1;} print x;", {"output":[19]})
        self.assertEqual(old["values"][0]["truncated_by"], "history")
        self.assertIn("older history unavailable", "\n".join(render_feedback(old)))
        long = explain("print " + "+".join(["1"]*30) + ";", {"output":[42]})
        self.assertEqual(long["values"][0]["truncated_by"], "max_nodes")
        self.assertEqual(len(long["values"][0]["nodes"]), 12)
        for item in c.workbook():
            program = c.compile_source(item.starter)
            plain = c.run_suite(program, item.suite)
            report = c.run_suite(program, item.suite, explain=True)
            for row in report["cases"]:
                self.assertEqual("explanation" in row, row["status"] == "fail")
                row.pop("explanation", None)
            self.assertEqual(plain, report)
        with self.assertRaises(TypeError):
            c.run_suite(program, item.suite, explain=1)

    def test_entry_points_and_invalid_combinations(self):
        for args, status in [
            (["test", str(EXAMPLES / "buggy_award.chalk"), str(EXAMPLES / "award.tests.json"),
              "--case", "threshold", "--explain", "--json"], 1),
            (["learn", "1", "--try", "--explain", "--case","One of each unit", "--json"], 1),
            (["learn", "1", "--hint","1", "--explain"], 2),
        ]:
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(main(args), status)
            if status == 1:
                report = json.loads(out.getvalue())
                self.assertEqual(report["cases"][0]["explanation"]["op"], "PRINT")
            else:
                self.assertIn("--explain requires", err.getvalue())
