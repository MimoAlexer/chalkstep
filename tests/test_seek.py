"""Reach precise dynamic instructions from each debugging entry point."""
import json
from io import BytesIO, StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import chalkstep as c
from chalkstep.debugger import debug_session

ROOT = Path(__file__).resolve().parents[1]
GCD = "examples/gcd.chalk"


def cli(*args, script="", status=0):
    result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *args],
                            input=script, cwd=ROOT, text=True, capture_output=True, timeout=30)
    assert result.returncode == status, (result.stdout, result.stderr)
    assert "Traceback" not in result.stderr
    return result


def controller(source, requests, *, status=0, **opts):
    stream = BytesIO(b"".join((json.dumps(req) + "\n").encode() for req in requests))
    replies = BytesIO()
    result = c.control_session(c.compile_source(source), stream, replies, **opts)
    assert result == status, replies.getvalue()
    return [json.loads(row) for row in replies.getvalue().splitlines()]


class SeekTests(unittest.TestCase):
    def test_bad_targets_are_atomic_and_no_history_can_move_forward(self):
        vm = c.Machine(c.compile_source("print 1;"))
        vm.seek(3)
        before = c.save_session(vm)
        for target in (None, 0, -1, True, 1.0, "2", 1, 2):
            with self.assertRaises(ValueError):
                vm.seek(target)
            self.assertEqual(c.save_session(vm), before)
        self.assertEqual(vm.seek(3), "seek")
        self.assertEqual(vm.seek(20), "halt")
        self.assertEqual((vm.steps, vm.spent, vm.output), (4, 4, (1,)))

    def test_seek_in_script_and_from_cli(self):
        result = cli("debug", GCD, "--start-step", "33",
                     script=(ROOT / "examples/seek.txt").read_text(encoding="utf-8"))
        self.assertEqual(result.stdout, "21\n")
        for marker in ("before #33  pc=14", "stack=[462, 147]", "before #51  pc=14",
                       "stack=[147, 21]", "before #15  pc=14", "steps=74  spent=110"):
            self.assertIn(marker, result.stderr)
        cli("debug", GCD, "--start-step", "0", status=2)
        cli("debug", GCD, "--start-step", "1" * 19, status=2)

    def test_divergence_case_and_expected_fault(self):
        result = cli("debug", "examples/buggy_award.chalk", "--start-step", "13",
                     "--suite", "examples/award.tests.json", "--case", "threshold",
                     script="step\nmatch\nquit\n", status=1)
        self.assertIn("before #13  pc=12", result.stderr)
        self.assertIn("stack=[75, 75]", result.stderr)
        self.assertIn("stepped GT", result.stderr)
        self.assertIn("FAIL", result.stderr)
        fault = cli("debug", "examples/fault.chalk", "--start-step", "999",
                    script="state\nseek 7\nquit\n", status=1)
        self.assertIn("division by zero", fault.stderr)
        self.assertIn("execution faulted", fault.stderr)
        self.assertIn("stack=[6, 0]", fault.stderr)

    def test_resume_into_retained_history_or_forward(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "two visits.chs")
            cli("debug", GCD, "--start-step", "33", "--history", "20", script=f"save {path}\n")
            rewind = cli("resume", path, "--start-step", "15", script="continue\n")
            self.assertIn("before #15  pc=14", rewind.stderr)
            self.assertIn("steps=74  spent=92", rewind.stderr)
            self.assertEqual(rewind.stdout, "21\n")
            forward = cli("resume", path, "--start-step", "51")
            self.assertIn("stack=[147, 21]", forward.stderr)
            self.assertIn("select a retained step", cli("resume", path, "--start-step", "1",
                                                        status=2).stderr)

    def test_output_and_undo_across_a_fault(self):
        vm = c.Machine(c.compile_source("print 8; print 9;"), history=20, output_limit=1)
        commands = StringIO("seek 7\nseek 3\nseek 4\noutput\nquit\n")
        out, err = StringIO(), StringIO()
        status = debug_session(vm, commands, out, err, start_step=20)
        self.assertEqual(status, 0)
        self.assertEqual(out.getvalue(), "8\n8\n")
        self.assertIn("output rewound to 0", err.getvalue())
        self.assertIn("output=[8]", err.getvalue())
        self.assertEqual((vm.steps, vm.spent), (3, 6))

    def test_controller_preserves_fault_until_actual_undo(self):
        def seek(n):
            return {"op": "seek", "step": n}
        replies = controller("print 4; print 9/0;",
                             [seek(40), seek(7), seek(8), seek(True), {"op":"state"},
                              seek(3), seek(5), {"op":"output"}], status=1)
        self.assertEqual([r["reason"] for r in replies],
                         ["fault", "request-error", "request-error", "request-error",
                          "state", "seek", "seek", "output"])
        self.assertEqual(replies[4]["state"]["stack"], [9, 0])
        self.assertTrue(replies[4]["state"]["faulted"])
        self.assertFalse(replies[5]["state"]["faulted"])
        self.assertEqual(replies[5]["state"]["output_count"], 0)
        self.assertEqual(replies[-1]["values"], [4])
        self.assertEqual(replies[-1]["state"]["spent"], 8)

    def test_first_marker_arrival_and_early_halt(self):
        rows = controller("print 5;", [{"op":"break","line":1}, {"op":"seek","step":1},
                                      {"op":"continue"}, {"op":"seek","step":99},
                                      {"op":"seek","step":4}, {"op":"preview"}])
        self.assertEqual([r["reason"] for r in rows],
                         ["break", "seek", "halt", "halt", "seek", "preview"])
        self.assertEqual(rows[-1]["event"]["op"], "HALT")
