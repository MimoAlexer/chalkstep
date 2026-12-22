"""Portable offline practice, JSON worksheets and constrained grading."""
from dataclasses import FrozenInstanceError
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import chalkstep as c
from chalkstep.practice import DEMO, interact, replies


ROOT = Path(__file__).resolve().parents[1]
ANSWERS = ["2", "1", "6", "7", "1", "ok", "1", "30", "3", "-3"]


class PracticeTests(unittest.TestCase):
    def test_builtin_prompts_and_reference_key(self):
        deck = c.practice()
        self.assertEqual([q.answer for q in deck.questions], ANSWERS)
        self.assertEqual([q.step for q in deck.questions], [10, 15, 20, 22, 24, 25, 29, 30, 34, 35])
        self.assertEqual(c.interpret(DEMO).output, (-3,))
        self.assertEqual((ROOT / "examples/practice.chalk").read_text(encoding="utf-8"), DEMO)
        self.assertEqual((ROOT / "examples/practice.txt").read_text(encoding="utf-8").splitlines(), ANSWERS)
        sheet = deck.sheet()
        self.assertEqual(sheet["count"], 10)
        for row in sheet["questions"]:
            self.assertFalse({"answer", "explanation", "after", "next_pc"} & row.keys())
            self.assertNotIn(" / limit", row["prompt"])
        sheet["questions"][0]["stack"][0] = 9
        self.assertEqual(deck.questions[0].before, (7, 3))
        with self.assertRaises(FrozenInstanceError):
            deck.focus = "branch"
        self.assertEqual([q.answer for q in c.practice(focus="branch").questions], ["ok", "30"])
        self.assertEqual(len(c.practice(focus="stack").questions), 8)

    def test_bounded_grading_and_syntax(self):
        deck = c.practice(count=2)
        self.assertEqual(deck.grade(["+02", "1"])["status"], "pass")
        report = deck.grade(["skip", "3"])
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["summary"], {"total": 2, "answered": 2, "remaining": 0,
                                             "correct": 0, "wrong": 2})
        self.assertEqual(report["results"][1]["answer"], "1")
        self.assertEqual(deck.grade(["2"])["status"], "incomplete")
        self.assertEqual(len(deck.grade([])["results"]), 0)
        for bad in ("1+1", "", "2" * 65, None, True):
            with self.assertRaisesRegex(ValueError, "answer 1"):
                deck.grade([bad])
        with self.assertRaises(TypeError):
            deck.grade("21")

        def excess():
            yield from ("2", "1", "6")
            raise AssertionError("read beyond the first extra answer")
        with self.assertRaisesRegex(ValueError, "extra answer"):
            deck.grade(excess())
        with self.assertRaisesRegex(ValueError, "64 characters"):
            deck.grade(replies(StringIO("0" * 10000)))
        for count in (False, -1, 0, 65, "3", 3.5):
            with self.assertRaises(ValueError):
                c.practice(count=count)
        for mode in (None, [], "bogus"):
            with self.assertRaises(ValueError):
                c.practice(focus=mode)

    def test_challenge_fault_vs_interrupted_generation(self):
        bad = c.compile_source("print 1/0;")
        deck = c.practice(bad)
        self.assertEqual(deck.grade(["fault"])["status"], "pass")
        self.assertIn("division by zero", deck.questions[0].explanation)
        with self.assertRaisesRegex(c.ChalkError, "division by zero"):
            c.practice(bad, focus="branch")
        with self.assertRaisesRegex(c.ChalkError, "instruction limit"):
            c.practice(count=1, limit=9)
        self.assertEqual(len(c.practice(count=1, limit=10).questions), 1)
        with self.assertRaises(c.OutputLimit):
            c.practice(c.compile_source("print 4; print 2+2;"), output_limit=0)
        with self.assertRaisesRegex(c.ChalkError, "instruction limit"):
            c.practice(c.compile_source("while 1 {}"), focus="stack", limit=40)
        empty = c.practice(c.compile_source("print 1;"))
        self.assertEqual(empty.grade([])["status"], "empty")
        self.assertEqual(c.practice(c.compile_source("print 1+2;", optimize=True)).questions, ())

    def test_interactive_wrong_invalid_quit_and_eof(self):
        deck = c.practice(count=3)
        for data in ("1+1\n2\nskip\nquit\n", "1+1\n2\nskip\n"):
            out = StringIO()
            report = interact(deck, StringIO(data), out)
            self.assertIn("Try again", out.getvalue())
            self.assertIn("Expected 1", out.getvalue())
            self.assertNotIn("Expected 6", out.getvalue())
            self.assertEqual(report["status"], "incomplete")
            self.assertEqual(report["summary"]["correct"], 1)
            self.assertEqual(report["summary"]["remaining"], 1)

    def test_cli_file_stdin_and_json_modes(self):
        def cli(*args, stdin="", status=0):
            run = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "practice", *map(str, args)],
                                 cwd=ROOT, capture_output=True, text=True, input=stdin, timeout=20)
            self.assertEqual(run.returncode, status, run.stdout + run.stderr)
            self.assertNotIn("Traceback", run.stderr)
            return run.stdout
        self.assertEqual(json.loads(cli("--sheet", "--json")), c.practice().sheet())
        self.assertEqual(json.loads(cli("--answers", "examples/practice.txt", "--json")),
                         c.practice().grade(ANSWERS))
        self.assertIn("1/1 correct", cli("--count", "1", stdin="2\n"))
        self.assertIn("Expected 2", cli("--count", "1", "--answers", "-", stdin="0\n", status=1))
        self.assertIn("1 unanswered", cli("--count", "2", "--answers", "-", stdin="2\n", status=3))
        self.assertIn("stack=[8, 4]", cli("-", "--asm", "--sheet", stdin="PUSH 8\nPUSH 4\nDIV\nPRINT\nHALT"))
        cli("-", "--sheet", "--optimize", stdin="print 3 + 4;", status=3)
        cli("--asm", status=2)
        cli("--json", status=2)
        cli("-", status=2)
        cli("-", "--answers", "-", status=2)
        cli("--count", 1, "--answers", "-", stdin="2\n1\n", status=2)
        cli("--answers", "-", stdin="1 + 1\n", status=2)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "practice exercise.chb"
            path.write_text(c.dumps(c.compile_source("input x; print x*2;")), encoding="utf-8")
            self.assertIn("1/1 correct", cli(path, "--bytecode", "--input", "x=4", stdin="8\n"))
