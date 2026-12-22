"""Follow a named starter case from its explanation to a real VM stop."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import chalkstep as c
from chalkstep.__main__ import main


ROOT = Path(__file__).resolve().parents[1]
COURSE = ROOT / "examples/workshop.course.json"
AWARD = ROOT / "examples/award.chalk"
SUITE = ROOT / "examples/award.tests.json"
ONE = ("--lesson", "clock", "--case", "One of each unit")


def entry(*args, commands="", expected=0):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err), patch.object(sys, "stdin", StringIO(commands)):
        code = main([str(x) for x in args])
    if code != expected:
        raise AssertionError((args, code, out.getvalue(), err.getvalue()))
    return out.getvalue(), err.getvalue()


class Starters(unittest.TestCase):
    def test_debugger_and_walk_match_first_explained_output(self):
        report = entry("learn", "1", "--try", "--explain", "--case", ONE[-1], expected=1)[0]
        self.assertIn("step #10  pc=9  PRINT", report)
        row = json.loads(entry("walk", *ONE, "--start", "10", "--count", "1", "--json")[0])
        self.assertEqual(row["name"], "<clock starter>")
        event, = row["rows"]
        self.assertEqual((event["step"], event["pc"], event["op"], event["printed"]), (10, 9, "PRINT", 0))
        script = (ROOT / "examples/starter.txt").read_text(encoding="utf-8")
        result, debug = entry("debug", *ONE, "--start-step", "10", commands=script, expected=3)
        self.assertEqual(result, "0\n")
        self.assertIn("expected 1, got 0", debug)
        self.assertIn("output 1 = 0", debug)
        self.assertIn("PENDING", debug.split("FAIL")[-1])

    def test_each_lesson_and_custom_course(self):
        for number, item in enumerate(c.workbook(), 1):
            first = c.load_cases(item.suite)[0]
            args = ("--lesson", number, "--case", first.name)
            walked = json.loads(entry("walk", *args, "--json", "--count", "1")[0])
            program = c.compile_source(item.starter, f"<{item.id} starter>")
            self.assertEqual(walked, c.walk(program, inputs=first.inputs, count=1))
        flags = ("--course", COURSE, "--lesson", "double", "--case", "One")
        output, report = entry("debug", *flags, commands="match\nquit\n", expected=1)
        self.assertEqual(output, "0\n")
        self.assertIn("expected 2, got 0", report)
        walk = json.loads(entry("walk", *flags, "--json")[0])
        self.assertEqual((walk["name"], walk["last_output"]), ("<double starter>", 0))

    def test_builtins_and_explicit_case_inputs(self):
        self.assertEqual(entry("walk", "--example", "walk"), entry("walk"))
        short = entry("debug", "--example", "walk", commands="continue\nquit\n")
        self.assertEqual(short[0], "1\n")
        practice = entry("debug", "--example", "practice", "--start-step", "30",
                         commands="preview\ncontinue\nquit\n")
        self.assertEqual(practice[0], "-3\n")
        self.assertIn("JZ", practice[1])
        saved = json.loads(entry("walk", AWARD, "--suite", SUITE, "--case", "threshold",
                                "--json", "--statements")[0])
        self.assertEqual(saved["last_output"], 1)

    def test_ambiguous_requests(self):
        for flags in (("debug",), ("debug", "--example", "walk", AWARD),
                      ("walk", "--example", "walk", AWARD),
                      ("walk", "--suite", SUITE, "--case", "threshold"),
                      ("walk", "--course", COURSE),
                      ("walk", "--lesson", "clock"), ("debug", "--lesson", "clock"),
                      ("walk", *ONE, "--asm"), ("debug", *ONE, "--bytecode"),
                      ("walk", *ONE, "--input", "seconds=0"), ("debug", "--case", "A")):
            with self.subTest(flags=flags):
                self.assertTrue(entry(*flags, expected=2)[1])
