"""Integration issues discovered during the release review."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ReleaseRegressions(unittest.TestCase):
    def command(self, *args, raw=b""):
        return subprocess.run([sys.executable, "-m", "chalkstep", *map(str, args)],
                              input=raw, capture_output=True, timeout=10, cwd=ROOT)

    def test_fault_is_json_and_stdout_is_transactional(self):
        for text, phase in ((b"print 1; print 3 / 0;", "runtime"), (b"print ;", "parse"),
                            (b"\xff", "io"), (b"while 1 {}", "limit")):
            proc = self.command("run", "-", "--trace", "--limit", "12", raw=text)
            self.assertIn(proc.returncode, (1, 2))
            self.assertEqual(proc.stdout, b"")
            records = [json.loads(row) for row in proc.stderr.splitlines()]
            self.assertEqual(records[-1]["error"]["phase"], phase)
            if phase == "runtime":
                self.assertIn(1, [row["printed"] for row in records[:-1]])
                self.assertEqual(records[-1]["error"]["column"], 18)

    def test_pause_on_fault_and_restart(self):
        proc = self.command("debug", "examples/fault.chalk",
                            raw=b"continue\nstate\nrestart\nstep\nquit\n")
        self.assertEqual(proc.returncode, 0)
        self.assertIn(b"division by zero", proc.stderr)
        self.assertIn(b"stack=[6, 0]", proc.stderr)
        self.assertEqual(proc.stderr.count(b"entry  pc=0"), 2)
        proc = self.command("debug", "examples/fault.chalk", raw=b"continue\n")
        self.assertEqual(proc.returncode, 1)

    def test_cli_history_and_watch_flags(self):
        debug = ("debug", "examples/gcd.chalk")
        flags = ("--history", "2", "--watch", "remainder")
        proc = self.command(*debug, *flags, raw=b"c\np\nback\nstate\nq\n")
        self.assertEqual(proc.returncode, 0)
        self.assertIn(b"watchpoint  pc=16", proc.stderr)
        self.assertIn(b"no earlier statement", proc.stderr)
        self.assertIn(b"stack=[147]", proc.stderr)
        for invalid in (("--history", "-1"), ("--history", "65537"), ("--watch", "missing")):
            self.assertEqual(self.command(*debug, *invalid).returncode, 2)

    def test_exclusive_compilation_and_compiled_debug(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "demo.chb"
            proc = self.command("compile", "examples/gcd.chalk", "-o", target)
            self.assertEqual(proc.returncode, 0)
            original = target.read_bytes()
            proc = self.command("compile", "examples/primes.chalk", "-o", target)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(target.read_bytes(), original)
            proc = self.command("disasm", "--bytecode", target)
            self.assertEqual(proc.returncode, 0)
            self.assertIn(b"MOD", proc.stdout)
            proc = self.command("debug", "--bytecode", target, "--break", "5",
                                raw=b"continue\ndelete 5\ncontinue\n")
            self.assertEqual(proc.returncode, 0)
            self.assertIn(b"breakpoint", proc.stderr)
            self.assertEqual(proc.stdout, b"21\n")
