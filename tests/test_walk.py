"""Narration is a view of real VM events, including skipped prefixes and faults."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import unittest

import chalkstep as c
from chalkstep.cli_options import _GROUPS, parser
from chalkstep.verify import OPCODES
from chalkstep.walk import EXAMPLE, MAX_ROWS, render_walk
from tests.test_preview_oracle import SOURCE, EXPECTED


ROOT = Path(__file__).resolve().parents[1]


class WalkTests(unittest.TestCase):
    def test_default_expression(self):
        self.assertEqual(EXAMPLE, (ROOT / "examples/stack.chalk").read_text(encoding="utf-8"))
        report = c.walk(c.compile_source(EXAMPLE))
        self.assertEqual((report["status"], report["last_output"], report["steps"]), ("halt", 1, 8))
        mul = report["rows"][4]
        self.assertEqual([mul[k] for k in ("pc", "op", "source", "column", "note")],
                         [4, "MUL", "*", 13, "2 * 3 = 6"])
        self.assertEqual((mul["before"], mul["after"]), ([7, 2, 3], [7, 6]))
        self.assertIn("[7, 2, 3] -> [7, 6]    2 * 3 = 6", render_walk(report))
        self.assertIsNone(report["next_step"])

    def test_pages_reconstruct_the_trace_and_all_opcodes(self):
        program = c.compile_source(SOURCE)
        values = {"n": 3}
        expected = [c.trace_record(t) for t in c.Machine(program, inputs=values).trace()]
        self.assertEqual(c.interpret(SOURCE, inputs=values).output, EXPECTED)
        actual = []
        labels = []
        start = 1
        while start is not None:
            page = c.walk(program, inputs=values, start=start, count=11)
            self.assertGreater(len(page["rows"]), 0)
            self.assertLessEqual(len(page["rows"]), 11)
            self.assertEqual(page["rows"][0]["step"], start)
            self.assertTrue(all(row["note"] for row in page["rows"]))
            labels.extend(row["function"] for row in page["rows"])
            actual.extend({k: row[k] for k in expected[0]} for row in page["rows"])
            self.assertEqual(page["steps"], len(actual))
            start = page["next_step"]
            if start is not None:
                self.assertEqual(start, len(actual) + 1)
                self.assertEqual(page["status"], "more")
        self.assertEqual(actual, expected)
        self.assertEqual({row["op"] for row in actual}, OPCODES)
        self.assertEqual(set(labels), {None, "pair", "square"})
        self.assertEqual(page["output_count"], len(EXPECTED))
        self.assertEqual(page["last_output"], EXPECTED[-1])
        self.assertEqual(c.walk(program, inputs=values, start=99999)["rows"], [])

    def test_stopping_at_the_exact_boundary(self):
        program = c.compile_source("print 1;")
        end = c.walk(program, count=4)
        self.assertEqual(end["status"], "halt")
        before = c.walk(program, count=3)
        self.assertEqual((before["status"], before["next_step"]), ("more", 4))
        self.assertEqual(c.walk(program, start=4)["rows"][0]["op"], "HALT")
        loop = c.compile_source("while 1 {}")
        report = c.walk(loop, start=9, count=1, limit=8)
        self.assertEqual((report["status"], report["steps"], report["rows"]), ("fault", 8, []))
        self.assertEqual(report["fault"]["step"], 9)
        self.assertEqual(report["fault"]["phase"], "limit")
        self.assertIsNone(report["next_step"])

    def test_fault_before_and_during_the_requested_page(self):
        program = c.compile_source("print 42; print 1 / 0;")
        full = c.walk(program)
        past = c.walk(program, start=1000)
        self.assertEqual(full["fault"], past["fault"])
        self.assertEqual((full["steps"], full["output_count"], full["last_output"]), (6, 1, 42))
        self.assertEqual((full["fault"]["op"], full["fault"]["stack"]), ("DIV", [1, 0]))
        self.assertEqual(len(full["rows"]), 6)
        self.assertEqual(past["rows"], [])
        self.assertIn("[1, 0] unchanged", render_walk(past))
        no_print = c.walk(program, start=4, output_limit=0)
        self.assertEqual(no_print["fault"]["op"], "PRINT")
        self.assertEqual(no_print["fault"]["stack"], [42])
        self.assertEqual(no_print["steps"], 2)

    def test_ranges_escaped_excerpt_and_large_stack(self):
        program = c.compile_source("print 7;")
        for bad in (True, False, 0, -1, 1.0, "1"):
            with self.assertRaises(ValueError):
                c.walk(program, start=bad)
            with self.assertRaises(ValueError):
                c.walk(program, count=bad)
        with self.assertRaises(ValueError):
            c.walk(program, count=MAX_ROWS + 1)
        wide = c.assemble("PUSH 9\n" * 12 + "PRINT\n" * 12 + "HALT")
        report = c.walk(wide)
        self.assertIn("... 7 more", render_walk(report))
        self.assertEqual(report["rows"][11]["after"], [9] * 12)
        control = c.Program("\x1b[31m" + "a" * 100, (
            c.Instruction("HALT", None, c.Span(0, 105)),), ())
        line = c.walk(control)["rows"][0]["source"]
        self.assertNotIn("\x1b", line)
        self.assertEqual(len(line), 67)

    def test_grouped_help_has_one_entry_per_command(self):
        cli = parser()
        names = [name for _, group in _GROUPS for name, _ in group]
        self.assertEqual(len(set(names)), len(names))
        subcommands, = (action for action in cli._actions
                        if isinstance(action, argparse._SubParsersAction))
        self.assertEqual(set(subcommands.choices), set(names))
        text = cli.format_help()
        self.assertLess(max(map(len, text.splitlines())), 85)
        self.assertIn("COMMAND", text)
        for title, rows in _GROUPS:
            self.assertIn(title, text)
            for name, description in rows:
                self.assertEqual(subcommands.choices[name].description, description)
                self.assertIn(f"  {name:<13} {description}", text)

    def test_cli_entry_points(self):
        def walk(*args, stdin=b"", status=0):
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "walk", *args],
                                    input=stdin, cwd=ROOT, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, status, result.stdout + result.stderr)
            self.assertNotIn(b"Traceback", result.stderr)
            return result.stdout.decode("utf-8")
        self.assertIn("#5  pc=4  MUL  @1:13", walk())
        page = json.loads(walk("examples/gcd.chalk", "--start", "12", "--count", "5", "--json"))
        self.assertEqual([r["op"] for r in page["rows"]], ["MARK", "LOAD", "LOAD", "MOD", "STORE"])
        self.assertEqual(page["next_step"], 17)
        self.assertEqual(page["rows"][3]["note"], "1071 % 462 = 147")
        self.assertIn("last=15", walk("examples/sum.csa", "--asm", "--input", "n=5",
                                       "--count", "250"))
        code = c.pack(c.compile_source(EXAMPLE, optimize=True))
        self.assertIn("last=1", walk("-", "--bytecode", stdin=code))
        self.assertIn("unchanged", walk("-", stdin=b"assert 0;", status=1))
        walk("--count", "257", status=2)
        walk("--asm", status=2)
        walk("--bytecode", status=2)
