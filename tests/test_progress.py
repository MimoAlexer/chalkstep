"""Whole-course scoring, no-write review, errors and per-case limits."""
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import chalkstep as c
from chalkstep.__main__ import main
from chalkstep.progress import read_answers, render_progress, write_starters


ROOT = Path(__file__).resolve().parents[1]
WORKSHOP = c.load_course((ROOT / "examples/workshop.course.json").read_text(encoding="utf-8"))


class CourseProgressTests(unittest.TestCase):
    def test_entire_workbook_and_no_solutions_needed(self):
        items = c.workbook()
        student = c.load_course(c.dump_course(items, include_solutions=False))
        answers = {item.id:item.solution for item in items}
        result = c.course_progress(answers,course=student)
        self.assertEqual(result["status"],"solved")
        s = result["summary"]
        self.assertEqual((s["solved"],s["cases"],s["passed"]),(12,130,130))
        self.assertEqual(s["steps"],sum(row["steps"] for row in result["lessons"]))
        self.assertEqual(c.course_progress(answers),result)
        self.assertNotIn("solution",str(result))
        empty = c.course_progress({})
        self.assertEqual(empty["summary"]["missing"],12)
        self.assertEqual(empty["status"],"incomplete")
        incomplete = c.course_progress({"clock":"input seconds; print 0;"})
        self.assertEqual(incomplete["summary"]["missing"],11)
        self.assertEqual(incomplete["lessons"][0]["status"],"failed")

    def test_missing_invalid_and_later_success(self):
        report = c.course_progress({"double":"// π\nprint absent;", "clamp":WORKSHOP[1].solution},
                                   course=WORKSHOP)
        first,second = report["lessons"]
        self.assertEqual(first["status"],"invalid")
        self.assertEqual(first["error"]["phase"],"resolve")
        self.assertEqual((first["error"]["line"],first["error"]["column"]),(2,7))
        self.assertEqual(second["status"],"solved")
        self.assertIn("1/2 solved",render_progress(report))
        partial = c.course_progress({"double":WORKSHOP[0].solution},course=WORKSHOP,total_limit=3)
        self.assertEqual(partial["status"],"incomplete")
        self.assertEqual(partial["summary"]["inconclusive"],1)
        self.assertEqual(partial["summary"]["missing"],1)
        self.assertEqual(partial["summary"]["steps"],3)
        per_case = c.course_progress({"double":WORKSHOP[0].solution},course=WORKSHOP,output_limit=0)
        self.assertEqual(per_case["lessons"][0]["status"],"failed")
        self.assertEqual(per_case["lessons"][0]["first"]["error"]["phase"],"limit")

    def test_mapping_validation(self):
        for bad in ([],1,{1:""},{False:""},{"double":1}):
            with self.assertRaises(TypeError):
                c.course_progress(bad)
        for kwargs in ({"limit":0},{"total_limit":False},{"output_limit":-1}):
            with self.assertRaises(ValueError):
                c.course_progress({},**kwargs)
        with self.assertRaises(ValueError):
            c.course_progress({"other":"print 1;"},course=WORKSHOP)

    def test_invalid_paths_and_utf8_rejected_before_execution(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            reserved = (WORKSHOP[0],replace(WORKSHOP[1], id="nul"))
            with self.assertRaises(ValueError):
                write_starters(root / "unsafe",reserved)
            self.assertFalse((root / "unsafe").exists())
            for name,content in (("bad",b"\xff"), ("large",b" "*(262144+1))):
                target = root / name
                target.mkdir()
                (target / "double.chalk").write_bytes(content)
                with self.assertRaises(ValueError):
                    read_answers(target,WORKSHOP)
            (root / "double.chalk").mkdir()
            with self.assertRaises(ValueError):
                read_answers(root,WORKSHOP)

    def test_cli_unsupported_combinations(self):
        for args in (["1","--progress","."],["--init-all","other","--json"],
                     ["--progress",".","--case","No"],["--progress",".","--explain"]):
            out,err = StringIO(),StringIO()
            with redirect_stdout(out),redirect_stderr(err):
                self.assertEqual(main(["learn",*args]),2)
            self.assertTrue(err.getvalue())
