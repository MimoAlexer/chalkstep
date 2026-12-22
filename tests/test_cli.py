"""Black-box tests of the same entry point that an extracted source tree exposes."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
LOOP = """let x = 2;
while x < 5 {
    print x;
    x = x + 1;
}
assert x == 5;
"""


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="chalkstep cli ")
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def cli(self, *args, stdin="", status=0):
        process = subprocess.run(
            [sys.executable, "-m", "chalkstep", *map(str, args)],
            cwd=ROOT,
            input=stdin,
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(process.returncode, status, (args, process.stdout, process.stderr))
        self.assertNotIn("Traceback", process.stderr)
        if status:
            self.assertTrue(process.stderr.strip(), args)
        return process

    def test_help_names_the_commands(self):
        help_text = self.cli("--help").stdout
        for command in ("run", "check", "debug", "disasm", "compile", "verify", "exec"):
            self.assertIn(command, help_text)

    def test_both_engines_read_source_from_stdin(self):
        for flags in ((), ("--reference",)):
            with self.subTest(flags=flags):
                result = self.cli("run", "-", *flags, stdin=LOOP)
                self.assertEqual(result.stdout, "2\n3\n4\n")
                self.assertEqual(result.stderr, "")

    def test_check_and_disasm_do_not_run_source(self):
        source = "assert 0;\nprint 1 / 0;\n"
        self.cli("check", "-", stdin=source)
        listing = self.cli("disasm", "-", stdin=source).stdout
        for op in ("ASSERT", "MARK", "DIV", "PRINT", "HALT"):
            self.assertIn(op, listing)

    def test_trace_is_json_lines_separate_from_program_output(self):
        result = self.cli("run", "-", "--trace", stdin="// sum\nprint 2 + 3;\n")
        self.assertEqual(result.stdout, "5\n")
        rows = [json.loads(line) for line in result.stderr.splitlines()]
        self.assertEqual([row["pc"] for row in rows], list(range(len(rows))))
        self.assertEqual(rows[0]["op"], "MARK")
        self.assertEqual(rows[-1]["op"], "HALT")
        for left, right in zip(rows, rows[1:]):
            self.assertEqual(left["after"], right["before"])
        add, = [row for row in rows if row["op"] == "ADD"]
        self.assertEqual((add["line"], add["before"], add["after"]), (2, [2, 3], [5]))

    def test_compiled_program_is_portable_between_processes(self):
        target = self.directory / "demo program.chb"
        self.cli("compile", "-", "-o", target, stdin=LOOP)
        self.assertIsInstance(json.loads(target.read_text(encoding="utf-8")), dict)
        self.cli("verify", target)
        result = self.cli("exec", target, "--trace")
        self.assertEqual(result.stdout, "2\n3\n4\n")
        rows = [json.loads(line) for line in result.stderr.splitlines()]
        self.assertEqual(sum(row["op"] == "PRINT" for row in rows), 3)
        self.assertEqual(rows[-1]["op"], "HALT")
        self.cli("exec", target, "--limit", "1", status=1)

    def test_bad_source_preserves_existing_artifact(self):
        target = self.directory / "keep.chb"
        target.write_bytes(b"previous contents")
        self.cli("compile", "-", "-o", target, stdin="print ;", status=1)
        self.assertEqual(target.read_bytes(), b"previous contents")

    def test_invalid_bytecode_never_runs(self):
        artifact = self.directory / "broken.chb"
        for data in ("{", "null", '{"code":[]}'):
            artifact.write_text(data, encoding="utf-8")
            for command in ("verify", "exec"):
                with self.subTest(data=data, command=command):
                    result = self.cli(command, artifact, status=1)
                    self.assertEqual(result.stdout, "")

    def test_diagnostic_locates_error_in_source_file(self):
        source = self.directory / "failure.chalk"
        source.write_text("// line 1\nprint 7 / 0;\n", encoding="utf-8")
        for flags in ((), ("--reference",)):
            with self.subTest(flags=flags):
                result = self.cli("run", source, *flags, status=1)
                self.assertIn("failure.chalk:2:", result.stderr)
                self.assertIn("print 7 / 0;", result.stderr)
                self.assertEqual(result.stdout, "")

    def test_limit_also_stops_empty_loops(self):
        for flags in ((), ("--reference",)):
            with self.subTest(flags=flags):
                result = self.cli("run", "-", "--limit", "32", *flags,
                                  stdin="while 1 { }", status=1)
                self.assertIn("limit", result.stderr.lower())

    def test_usage_and_io_errors_have_distinct_status(self):
        self.cli("run", self.directory / "missing.chalk", status=2)
        self.cli("debug", "-", status=2)
        self.cli("run", "-", "--limit", "-1", stdin="print 5;", status=2)

    def test_breakpoint_rearms_on_next_iteration(self):
        source = self.directory / "loop.chalk"
        source.write_text(LOOP, encoding="utf-8")
        # Stop before the first print, resume, then quit before the second.
        result = self.cli("debug", source, "--break", "3",
                          stdin="continue\nstate\ncontinue\nquit\n")
        self.assertEqual(result.stdout, "2\n")
        self.assertIn("breakpoint", result.stderr.lower())

    def test_debugger_can_step_delete_and_finish(self):
        source = self.directory / "loop.chalk"
        source.write_text(LOOP, encoding="utf-8")
        commands = "break 3\ncontinue\nstep\nstate\nnext\ndelete 3\ncontinue\n"
        result = self.cli("debug", source, stdin=commands)
        self.assertEqual(result.stdout, "2\n3\n4\n")
        self.assertIn("breakpoint", result.stderr.lower())

    def test_debugger_quits_on_eof_without_running(self):
        source = self.directory / "loop.chalk"
        source.write_text(LOOP, encoding="utf-8")
        result = self.cli("debug", source)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()

