"""A trace table pauses on line visits without requiring interactive stdin."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

import chalkstep as c
from chalkstep.__main__ import main
from chalkstep.table import render_table


ROOT = Path(__file__).resolve().parents[1]
GCD = ROOT / "examples/gcd.chalk"
P = c.compile_source(GCD.read_text(encoding="utf-8"), str(GCD))
VALUES = ("a", "b", "a % b")
CLI = ("--at", "4", "--value", "a", "--value", "b", "--value", "a % b")


def cli(*args):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = main(["walk", str(GCD), *args])
    return status, out.getvalue(), err.getvalue()


class Tables(unittest.TestCase):
    def test_euclid_and_zero_divisor_in_last_cell(self):
        data = c.trace_table(P, 4, VALUES)
        self.assertEqual((data["steps"], data["output_count"], data["last_output"]), (74, 1, 21))
        self.assertEqual([r["values"] for r in data["rows"]],
                         [[1071, 462, 147], [462, 147, 21], [147, 21, 0], [21, 0, None]])
        self.assertEqual([r["step"] for r in data["rows"]], [7, 25, 43, 61])
        error, = data["rows"][-1]["errors"]
        self.assertEqual((error["index"], error["start"], error["end"]), (2, 2, 3))
        self.assertIsNone(data["fault"])
        self.assertEqual(cli(*CLI), (0, render_table(data) + "\n", ""))
        self.assertEqual(json.loads(cli(*CLI, "--json")[1]), data)
        self.assertIn("! hit 4  expression 3", render_table(data))

    def test_page_boundaries_and_lookahead(self):
        for start in range(1, 7):
            for count in range(1, 6):
                data = c.trace_table(P, 4, VALUES, start=start, count=count)
                self.assertEqual([r["hit"] for r in data["rows"]], list(range(start, min(start+count, 5))))
                if start + count <= 4:
                    self.assertEqual((data["status"], data["next_hit"], data["next_step"]),
                                     ("more", start+count, 7+18*(start+count-1)))
                    self.assertEqual(data["steps"], data["next_step"]-1)
                else:
                    self.assertEqual((data["status"], data["next_hit"], data["steps"]),
                                     ("halt", None, 74))
                if start > 4:
                    self.assertIn("No matching visits", render_table(data))

    def test_repeated_line_shadow_and_argument_values(self):
        raw = "fn square(x)=x*x;\nlet x=2; { const x=3; print x; } print x;\nprint square(4)+square(5);"
        for opt in (False, True):
            program = c.compile_source(raw, optimize=opt)
            locals_ = c.trace_table(program, 2, ["x"])
            self.assertEqual([row["values"][0] for row in locals_["rows"]], [None, 2, 3, 2])
            self.assertEqual(len(set(row["column"] for row in locals_["rows"])), 4)
            calls = c.trace_table(program, 1, ("x", "x*x"))
            self.assertEqual([row["values"] for row in calls["rows"]], [[4, 16], [5, 25]])
            self.assertEqual([row["op"] for row in calls["rows"]], ["SITE", "SITE"])
            self.assertEqual([row["output_count"] for row in calls["rows"]], [2, 2])

    def test_guest_error_is_distinct_from_probe_error(self):
        source = "let x=0;\nprint 1;\nprint 1/x;"
        table = c.trace_table(c.compile_source(source), 2, ["1/x", "x?1/x:0"])
        self.assertEqual(table["rows"][0]["values"], [None, 0])
        self.assertEqual((table["status"], table["fault"]["op"]), ("fault", "DIV"))
        self.assertEqual(table["last_output"], 1)
        self.assertIn("unchanged", render_table(table))
        cutoff = c.trace_table(P, 4, VALUES, count=1, limit=8)
        self.assertEqual((cutoff["steps"], cutoff["status"], cutoff["next_hit"]), (8, "fault", None))
        self.assertEqual(cli(*CLI, "--limit", "8")[0], 1)
        self.assertEqual(c.trace_table(P, 4, VALUES, output_limit=0)["fault"]["op"], "PRINT")

    def test_bounded_columns_spans_and_read_only_language(self):
        for columns in ([], ["a"]*9, "a", ["missing"], ["a = 7"], ["print a;"],
                        ["square(2)"], [None], ["a"*513]):
            with self.assertRaises(ValueError, msg=repr(columns)):
                c.trace_table(P, 4, columns)
        for options in ({"count": 0}, {"count": 257}, {"start": True}):
            with self.assertRaises(ValueError):
                c.trace_table(P, 4, VALUES, **options)
        with self.assertRaises(ValueError):
            c.trace_table(P, 1, VALUES)
        table = c.trace_table(P, 4, ["a", "a", "a - a // a long expression \x1b"])
        self.assertNotIn("\x1b", render_table(table))
        self.assertIn("[2]", render_table(table))
        self.assertIn("[3]", render_table(table))
        for flags in (("--at", "4"), ("--value", "a"), ("--at", "4", "--value", "a=7")):
            self.assertEqual(cli(*flags)[0], 2)
