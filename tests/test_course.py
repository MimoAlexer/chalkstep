"""Custom course data must be bounded, portable and independent of the host."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import chalkstep as c


ROOT = Path(__file__).resolve().parents[1]
WORKSHOP = ROOT / "examples/workshop.course.json"
TEXT = WORKSHOP.read_text(encoding="utf-8")
DATA = json.loads(TEXT)
FIRST, SECOND = DATA["lessons"]


def document(*entries):
    return json.dumps({"format": "chalkstep-course/1", "lessons": list(entries)})


class CourseTests(unittest.TestCase):
    def test_workbook_and_student_round_trips(self):
        for group in (c.workbook(), c.load_course(TEXT)):
            exported = c.dump_course(group)
            again = c.load_course(exported)
            self.assertEqual(c.dump_course(again), exported)
            for expected, observed in zip(group, again, strict=True):
                self.assertEqual(replace(expected, suite=observed.suite), observed)
                self.assertEqual(c.load_cases(expected.suite), c.load_cases(observed.suite))
                self.assertEqual(c.lesson(observed.id, course=again), observed)
            student = c.dump_course(group, include_solutions=False)
            self.assertTrue(all("solution" not in row for row in json.loads(student)["lessons"]))
            self.assertTrue(all(item.solution is None for item in c.load_course(student)))
        self.assertTrue(c.load_cases(c.load_course(TEXT)[0].suite)[1].exact_bindings)
        with self.assertRaises(ValueError):
            c.lesson("clock", course=c.load_course(TEXT))
        with self.assertRaises(ValueError):
            c.lesson("clock", course=())

    def test_loading_is_data_only(self):
        row = FIRST | {"prompt": "Printable π", "starter": "// tab\tλ\r\n@", "solution": "while 1 {}"}
        result, = c.load_course(document(row))
        self.assertEqual(result.starter, row["starter"])
        self.assertEqual(result.solution, row["solution"])
        self.assertIn("--course COURSE", result.describe(custom=True))
        with self.assertRaises(c.ChalkError):
            c.compile_source(result.starter)

    def test_nonprintable_malformed_unknown_and_duplicate_fields(self):
        changes = [
            {"id": "a-b-"}, {"id": "a--b"}, {"id": "../clock"}, {"id": True}, {"id": "a" * 33},
            {"title": "\u202eSpoof"}, {"prompt": "\x1b[2J"}, {"title": " "}, {"prompt": "x" * 4097},
            {"hints": ["one"]}, {"hints": ["fine", "bad\nline"]}, {"hints": ["x", 3]},
            {"starter": "// \rprint 0;"}, {"starter": "let x=1; // \x1b[31m"},
            {"solution": None}, {"solution": "// \ud800"}, {"solution": "a" * 65537},
            {"suite": "cases.json"}, {"suite": {"format": "chalkstep-tests/1", "cases": []}},
            {"path": "somewhere"}, {"limit": 100}, {"suite": {"url": "ignore"}},
        ]
        for change in changes:
            with self.subTest(change=list(change)), self.assertRaises(c.ChalkError) as failure:
                c.load_course(document(FIRST | change))
            self.assertEqual(failure.exception.phase, "course")
        for data in (document(), document(FIRST, FIRST), document(FIRST, {}), "[]", '{"format":NaN}',
                     TEXT.replace('"double"', '3.5', 1),
                     TEXT.replace('"id": "double"', '"id":"other","id":"double"', 1),
                     TEXT.replace('"x": 0', '"x":0,"x":0', 1),
                     '{"format":"chalkstep-course/2","lessons":[]}', "[" * 10000):
            with self.assertRaises(c.ChalkError) as failure:
                c.load_course(data)
            self.assertEqual(failure.exception.phase, "course")

    def test_catalog_caps_and_writer_revalidation(self):
        def entry(i, count):
            return FIRST | {"id": f"task-{i}", "suite": {
                "format": "chalkstep-tests/1",
                "cases": [{"name": f"case {k}", "output": []} for k in range(count)]}}
        self.assertEqual(len(c.load_course(document(entry(1, 256), entry(2, 256)))), 2)
        with self.assertRaisesRegex(c.ChalkError, "exceeds 512"):
            c.load_course(document(entry(1, 256), entry(2, 256), entry(3, 1)))
        with self.assertRaises(c.ChalkError):
            c.load_course(document(*(entry(i, 1) for i in range(33))))
        with self.assertRaisesRegex(c.ChalkError, "1 MiB"):
            c.load_course("有" * (1024 * 1024 // 3 + 1))
        first = c.load_course(TEXT)[0]
        for item in (replace(first, id=""), replace(first, hints=("one",)), replace(first, suite="{}")):
            with self.assertRaises(c.ChalkError):
                c.dump_course([item])
        with self.assertRaises(TypeError):
            c.dump_course([first], include_solutions=1)
        with self.assertRaises(TypeError):
            c.dump_course(["invalid"])
        with self.assertRaises(TypeError):
            c.load_course(b"bad")

    def test_workshop_end_to_end_solution_starter_and_exact_globals(self):
        for task in c.load_course(TEXT):
            self.assertGreater(c.run_suite(c.compile_source(task.starter), task.suite)["summary"]["failed"], 0)
            solved = c.run_suite(c.compile_source(task.solution), task.suite)
            self.assertEqual(solved["summary"]["passed"], len(c.load_cases(task.suite)))
        double = c.load_course(TEXT)[0]
        extra = c.compile_source("input x; let y=x+x; print y;")
        report = c.run_suite(extra, double.suite)
        self.assertEqual(report["cases"][0]["difference"]["field"], "globals.y")

    def test_cli_custom_exports_debugger_and_replay(self):
        def cli(*args, stdin="", status=0):
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *map(str, args)],
                                    cwd=ROOT, input=stdin, text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, status, result.stdout + result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            return result
        learn = ("learn", "--course", WORKSHOP)
        self.assertIn("Limit a score", cli(*learn).stdout)
        self.assertIn("learn --course COURSE double", cli(*learn, "double").stdout)
        cli(*learn, "clock", status=2)
        cli("learn", "--course", "-", status=2)
        cli("learn", "--student", status=2)
        exported = cli("learn", "clock", "--student", "--export", "-")
        self.assertIsNone(c.load_course(exported.stdout)[0].solution)
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "class exercises.json"
            cli(*learn, "double", "--student", "--export", destination)
            original = destination.read_bytes()
            cli(*learn, "--export", destination, status=2)
            self.assertEqual(destination.read_bytes(), original)
            student = ("learn", "--course", destination, "double")
            cli(*student, "--solution", status=2)
            answer = cli(*learn, "double", "--solution").stdout
            result = cli(*student, "--check", "-", "--json", stdin=answer)
            self.assertEqual(json.loads(result.stdout)["summary"]["passed"], 2)
            file = Path(folder) / "student.chalk"
            cli(*student, "--init", file)
            session = Path(folder) / "student.chs"
            flags = ("--course", destination, "--lesson", "double", "--case", "One")
            cli("debug", file, *flags, stdin=f"step\nsave {session}\nquit\n", status=3)
            resumed = cli("resume", session, *flags, stdin="match\nquit\n", status=1)
            self.assertIn("expected 2, got 0", resumed.stderr)
            cli("debug", file, "--course", destination, status=2)
            cli("debug", file, "--course", "-", "--lesson", "double", status=2)
            invalid = Path(folder) / "invalid.json"
            invalid.write_text('{"format":false}', encoding="utf-8")
            rejected = cli("learn", "--course", invalid, "double", "--check", "-", "--json", status=1)
            self.assertEqual(json.loads(rejected.stdout)["error"]["name"], str(invalid))
