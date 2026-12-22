"""Learner entry points with and without a source file."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

import chalkstep as c
from chalkstep.__main__ import main


ROOT = Path(__file__).resolve().parents[1]
COURSE = ROOT / "examples/workshop.course.json"


def cli(*args, status=0):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        actual = main([str(value) for value in args])
    assert actual == status, (args, actual, out.getvalue(), err.getvalue())
    return out.getvalue(), err.getvalue()


class FirstRunTests(unittest.TestCase):
    def test_empty_launch_is_self_guiding(self):
        out, err = cli()
        self.assertEqual(err, "")
        self.assertIn("Start here", out)
        self.assertIn("python3 -m chalkstep walk", out)
        self.assertIn("COMMAND --help", out)
        self.assertIn("learn 1", cli("learn")[0])
        self.assertIn("learn clock", cli("learn")[0])
        self.assertIn("learn clock --try", cli("learn", "1")[0])
        self.assertIn("#2  pc=1  PUSH 1", cli("walk", "--optimize")[0])

    def test_all_numbers_and_stable_ids(self):
        custom = c.load_course(COURSE.read_text(encoding="utf-8"))
        for items in (c.workbook(), custom):
            for index, item in enumerate(items, 1):
                self.assertIs(c.lesson(str(index), course=items), item)
                self.assertIs(c.lesson(item.id, course=items), item)
            for invalid in ("", "0", "-1", "01", "１", "1" * 5000, str(len(items) + 1)):
                with self.assertRaises(ValueError):
                    c.lesson(invalid, course=items)
        self.assertEqual(cli("learn", "12", "--starter"), cli("learn", "table", "--starter"))
        self.assertEqual(cli("learn", "1", "--self-check", "--json"),
                         cli("learn", "clock", "--self-check", "--json"))

    def test_in_memory_trial_grades_real_starter_for_all_lessons(self):
        for index, item in enumerate(c.workbook(), 1):
            out, err = cli("learn", index, "--try", "--json", status=1)
            self.assertEqual(err, "")
            self.assertEqual(json.loads(out), c.run_suite(c.compile_source(item.starter), item.suite))
        result, _ = cli("learn", 1, "--try", "--case", "One of each unit", status=1)
        self.assertIn("learn clock --hint 1", result)
        self.assertIn("3661", result)
        out, _ = cli("learn", 1, "--try", "--case", "Zero time", "--json")
        self.assertEqual(json.loads(out)["summary"]["passed"], 1)
        self.assertIn("exercise ID", cli("learn", "--try", status=2)[1])
        self.assertIn("unknown exercise", cli("learn", "99", "--try", status=2)[1])

    def test_custom_order_and_budgeted_report(self):
        root = ("learn", "--course", COURSE)
        self.assertIn("learn --course COURSE double", cli(*root)[0])
        self.assertEqual(cli(*root, 1, "--cases"), cli(*root, "double", "--cases"))
        self.assertIn("learn --course COURSE double --hint 1", cli(*root, 1, "--try", status=1)[0])
        trial, _ = cli(*root, 1, "--try", "--json", status=1)
        self.assertEqual(json.loads(trial)["summary"]["passed"], 1)
        short, _ = cli(*root, 1, "--try", "--json", "--limit", 1, status=1)
        self.assertEqual(json.loads(short)["summary"]["passed"], 0)
        bad, _ = cli(*root, 1, "--try", "--case", "none", "--json", status=1)
        self.assertEqual(json.loads(bad)["error"]["phase"], "suite")
