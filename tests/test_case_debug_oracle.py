"""Acceptance tests for grading a student's work inside the CLI debugger."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


PROGRAM = """input n;
let value = n * 2;
print n;
print value;
value = value + 1;
assert n != 0;
print value;
"""
CASES = [
    {"name": "complete", "inputs": {"n": 4}, "output": [4, 8, 9], "bindings": {"value": 9}},
    {"name": "wrong second", "inputs": {"n": 4}, "output": [4, 701, 9]},
    {"name": "extra print", "inputs": {"n": 4}, "output": [4]},
    {"name": "missing print", "inputs": {"n": 4}, "output": [4, 8, 9, 10]},
    {"name": "wrong final", "inputs": {"n": 4}, "output": [4, 8, 9], "bindings": {"value": 8}},
    {"name": "negative", "inputs": {"n": -2}, "output": [-2, -4, -3]},
    {"name": "expected fault", "inputs": {"n": 0},
     "error": {"phase": "runtime", "line": 6, "column": 1, "message": "assertion failed"}},
    {"name": "wrong location", "inputs": {"n": 0}, "error": {"phase": "runtime", "line": 7}},
    {"name": "unexpected fault", "inputs": {"n": 0}, "output": [0, 0, 1]},
    {"name": "missing fault", "inputs": {"n": 4}, "error": {"phase": "runtime"}},
]


class CaseDebugOracle(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="chalkstep class ")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source = self.folder / "student work.chalk"
        self.suite = self.folder / "teacher tests.json"
        self.source.write_text(PROGRAM, encoding="utf-8")
        self.suite.write_text(json.dumps({"format": "chalkstep-tests/1", "cases": CASES}),
                              encoding="utf-8")

    def cli(self, *args, commands="", status=0):
        # Exercise the public module from the project root in a fresh process.
        result = subprocess.run(
            [sys.executable, "-B", "-m", "chalkstep", *map(str, args)],
            input=commands, capture_output=True, text=True, timeout=15,
        )
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode, status, (args, commands, result.stdout, result.stderr))
        return result

    def session(self, name, commands, status, expected, *flags, saved=None):
        action, path = ("debug", self.source) if saved is None else ("resume", saved)
        proc = self.cli(action, path, "--suite", self.suite, "--case", name, *flags,
                        commands=commands, status=status)
        self.assertEqual(proc.stdout, "".join(f"{x}\n" for x in expected))
        return proc.stderr

    def test_plain_debug_and_independent_case_results(self):
        plain = ("debug", self.source, "--input", "n=4")
        self.assertEqual(self.cli(*plain, commands="quit\n").stdout, "")
        self.assertEqual(self.cli(*plain, commands="continue\nquit\n").stdout, "4\n8\n9\n")
        raw = self.cli("test", self.source, self.suite, "--json", status=1).stdout
        passing = {r["name"] for r in json.loads(raw)["cases"] if r["status"] == "pass"}
        self.assertEqual(passing, {"complete", "negative", "expected fault"})

    def test_match_stops_on_first_observable_difference(self):
        for case, code, expected in [
            ("complete", 0, [4, 8, 9]),
            ("negative", 0, [-2, -4, -3]),
            ("wrong second", 1, [4, 8]),
            ("extra print", 1, [4, 8]),
            ("missing print", 1, [4, 8, 9]),
            ("wrong final", 1, [4, 8, 9]),
            ("expected fault", 0, [0, 0]),
            ("wrong location", 1, [0, 0]),
            ("unexpected fault", 1, [0, 0]),
            ("missing fault", 1, [4, 8, 9]),
        ]:
            with self.subTest(case=case):
                self.session(case, "match\nexpect\nquit\n", code, expected)

    def test_expect_reports_without_advancing(self):
        one = self.session("wrong second", "match\nexpect\n", 1, [4, 8])
        two = self.session("wrong second", "match\nexpect\nexpect\n", 1, [4, 8])
        self.assertGreater(two.count("701"), one.count("701"))
        self.session("complete", "expect\nquit\n", 3, [])

    def test_match_respects_normal_stops(self):
        self.session("complete", "match\n", 3, [4], "--break", "4")
        self.session("complete", "match\nmatch\n", 0, [4, 8, 9], "--break", "4")
        self.session("complete", "match\n", 3, [], "--watch", "value")
        self.session("complete", "match\nmatch\n", 3, [4, 8], "--watch", "value")
        self.session("complete", "match\nmatch\nmatch\n", 0, [4, 8, 9], "--watch", "value")

    def test_verdict_tracks_rewind_and_restart(self):
        # The debugger cannot erase an integer that the terminal already printed.
        for command in ("back", "prev", "restart"):
            with self.subTest(command=command):
                self.session("wrong second", f"match\n{command}\nexpect\nquit\n", 3, [4, 8])
        self.session("wrong second", "match\nback\nmatch\n", 1, [4, 8, 8])
        self.session("wrong second", "match\nrestart\nmatch\n", 1, [4, 8, 4, 8])
        self.session("complete", "match\nprev\nexpect\n", 3, [4, 8, 9])
        self.session("expected fault", "match\nback\nexpect\n", 3, [0, 0])

    def test_resume_uses_saved_prefix_without_reprinting_it(self):
        saved = self.folder / "after first.chs"
        self.session("complete", f"match\nsave {saved}\nquit\n", 3, [4], "--break", "4")
        self.assertEqual(json.loads(saved.read_text(encoding="utf-8"))["inputs"], {"n": 4})
        self.session("complete", "expect\nmatch\nquit\n", 0, [8, 9], saved=saved)
        self.session("wrong second", "match\nquit\n", 1, [8], saved=saved)

    def test_workbook_supplies_3661_seconds(self):
        clock = self.folder / "clock.chalk"
        clock.write_text("input seconds;\nassert seconds == 3661;\nprint seconds / 3600;\n"
                         "print seconds / 60 % 60;\nprint seconds % 60;\n", encoding="utf-8")
        result = self.cli("debug", clock, "--lesson", "clock", "--case", "One of each unit",
                          commands="expect\nmatch\nexpect\nquit\n")
        self.assertEqual(result.stdout, "1\n1\n1\n")


if __name__ == "__main__":
    unittest.main()
