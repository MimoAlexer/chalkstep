"""Protocol grammar, stop fidelity, stream bounds and CLI failure paths."""
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import chalkstep as c
from chalkstep.control import MAX_LINE, MAX_RESPONSE

ROOT = Path(__file__).resolve().parents[1]
GCD = (ROOT / "examples/gcd.chalk").read_text(encoding="utf-8")
DEMO = (ROOT / "examples/control.jsonl").read_bytes()


def commands(*rows):
    return b"".join((json.dumps({"op": row} if isinstance(row, str) else row)
                     + "\n").encode() for row in rows)


def exchange(source, stream, *, status=0, **kwargs):
    request = BytesIO(stream)
    output = BytesIO()
    program = c.compile_source(source) if isinstance(source, str) else source
    code = c.control_session(program, request, output, **kwargs)
    assert code == status, output.getvalue()[:3000]
    assert not request.closed and not output.closed
    return [json.loads(line) for line in output.getvalue().splitlines()]


class HostTests(unittest.TestCase):
    def test_worked_requests_and_status(self):
        rows = exchange(GCD, DEMO)
        self.assertEqual([r["seq"] for r in rows], list(range(1, 10)))
        self.assertEqual(rows[1]["reason"], "breakpoint")
        self.assertEqual(rows[2]["state"]["variables"], {"a": 1071, "b": 462})
        self.assertEqual(rows[3]["value"], 147)
        self.assertEqual(rows[5]["reason"], "halt")
        self.assertEqual(rows[6]["values"], [21])
        self.assertEqual([r["op"] for r in rows[7]["events"]], ["PRINT", "HALT"])
        self.assertEqual(rows[-1]["state"]["steps"], 74)
        self.assertEqual(exchange("", b""), [])

    def test_strict_request_data_rejections_are_atomic(self):
        rejected = [
            b"{}", b'{"op":"step","op":"step"}', b'{"op":"state","id":1}', b"true",
            b'{"op":"restart"}', b'{"op":"save","path":"no"}', b'{"op":"back"}',
            b'{"op":"break","pc":true}', b'{"op":"break","line":0}', b'{"op":"break","pc":1.0}',
            b'{"op":"break","pc":NaN}', b'{"op":"break","pc":1,"line":1}',
            b'{"op":"continue","quantum":0}', b'{"op":"continue","quantum":null}',
            b'{"op":"continue","quantum":999999999999999999999}',
            b'{"op":"inspect","expression":"a = 4"}', b'{"op":"inspect","expression":"f()"}',
            b'{"op":"inspect","expression":"\\ud800"}', b'{"op":"break","line":5,"condition":false}',
            b'{"op":"watch","name":"missing"}', b'{"op":"unwatch","name":"a"}',
            b'{"op":"history","count":17}', b'{"op":"output","count":1025}',
            b'{"op":"output","start":1}', b'{"op":"output","count":false}',
            b'{"op":"next"}{"op":"next"}', b"\xff", b"", b"[" * 2000 + b"]" * 2000,
        ]
        rows = exchange(GCD, b"\n".join(rejected) + b"\n" + commands("state", "continue"), status=1)
        self.assertEqual(len(rows), len(rejected) + 2)
        for row in rows[:-2]:
            self.assertFalse(row["ok"])
            self.assertEqual(row["state"]["spent"], 0)
            self.assertFalse(row["state"]["faulted"])
        self.assertEqual(rows[-2]["state"]["breakpoints"], [])
        self.assertEqual(rows[-1]["state"]["last_output"], 21)

    def test_hard_limits_and_partial_writes(self):
        rows = exchange("print 1;", commands("preview", "step", "continue"), max_requests=1, status=1)
        self.assertEqual([r["reason"] for r in rows], ["preview", "limit"])
        self.assertEqual(rows[-1]["state"]["steps"], 0)
        rows = exchange("", b" " * MAX_LINE + commands("step", "state"), status=1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["reason"], "limit")
        boundary = b" " * (MAX_LINE - len(commands("step"))) + commands("step")
        self.assertTrue(exchange("", boundary)[0]["state"]["halted"])
        with patch("chalkstep.control.MAX_TRAFFIC", MAX_RESPONSE + 2048):
            rows = exchange("print 2;", commands("step", "continue", "state"), status=1)
        self.assertEqual(rows[-1]["reason"], "limit")
        self.assertEqual(rows[-1]["state"]["steps"], 1)
        for cap in (0, True, 4097, 1.0):
            with self.assertRaises(ValueError):
                exchange("", b"", max_requests=cap)

        class Narrow(BytesIO):
            def write(self, data):
                return super().write(data[:3])

        out = Narrow()
        self.assertEqual(c.control_session(c.compile_source(""), BytesIO(DEMO.splitlines()[2]), out), 0)
        self.assertEqual(json.loads(out.getvalue())["reason"], "state")
        with self.assertRaises(TypeError):
            c.control_session(c.compile_source(""), StringIO("{}\n"), out)

    def test_condition_failure_and_break_priority(self):
        rows = exchange("let i=0;\nwhile i<3 {\ni=i+1;}\nprint i;", commands(
            {"op":"break", "line":2, "condition":"i == 2"}, "continue", "state",
            {"op":"break", "line":2, "condition":"1/0"}, "continue", "continue", "output"))
        self.assertEqual(rows[2]["state"]["variables"], {"i": 2})
        self.assertEqual(rows[4]["reason"], "condition-error")
        self.assertTrue(rows[4]["ok"])
        self.assertEqual(rows[4]["condition_error"]["phase"], "condition")
        self.assertFalse(rows[4]["state"]["faulted"])
        self.assertEqual(rows[-1]["values"], [3])
        simultaneous = exchange("print 1;", commands(
            {"op":"break", "pc":1}, {"op":"continue", "quantum":1}, "continue"))
        self.assertEqual(simultaneous[1]["reason"], "breakpoint")
        self.assertEqual(simultaneous[1]["state"]["spent"], 1)

    def test_output_fault_rewind_and_no_budget_refund(self):
        rows = exchange("print 9; print 2;", commands(
            "continue", "state", "preview", {"op":"inspect","expression":"1/0"}, "continue",
            {"op":"rewind","step":42}, "state", "output", "back", "state", "prev", "prev", "output"),
            status=1, output_limit=1)
        self.assertEqual(rows[0]["reason"], "fault")
        self.assertEqual(rows[0]["error"]["phase"], "limit")
        state = rows[1]["state"]
        self.assertEqual((state["pc"], state["spent"], state["steps"], state["stack"]), (5, 5, 5, [2]))
        self.assertEqual([r["reason"] for r in rows[2:5]],
                         ["inspection-error", "inspection-error", "request-error"])
        self.assertEqual(rows[6]["state"]["fault"], rows[0]["error"])
        self.assertEqual(rows[7]["values"], [9])
        self.assertIsNone(rows[9]["state"]["fault"])
        self.assertEqual(rows[-1]["values"], [])
        self.assertEqual((rows[-1]["state"]["steps"], rows[-1]["state"]["spent"]), (0, 5))
        exhausted = exchange("print 7;", commands("step", "back", "step"), limit=1, status=1)
        self.assertEqual(exhausted[-1]["error"]["phase"], "limit")
        self.assertEqual(exhausted[-1]["state"]["steps"], 0)

    def test_functions_stops_and_undo(self):
        file = ROOT / "examples/functions.chalk"
        rows = exchange(file.read_text(encoding="utf-8"), commands(
            {"op":"break","pc":21}, "continue", "state", "finish", "state", "over",
            {"op":"rewind","step":22}, "step", "next", "until-print", "continue", "state"),
            inputs={"x":3,"y":4})
        self.assertEqual([f["name"] for f in rows[2]["state"]["frames"]], ["distance2","square"])
        self.assertEqual(rows[3]["reason"], "return")
        self.assertEqual(rows[4]["state"]["stack"], [9])
        self.assertEqual(rows[5]["reason"], "return")
        self.assertEqual(rows[6]["state"]["pc"], 21)
        self.assertEqual(rows[7]["event"]["op"], "MUL")
        self.assertEqual(rows[8]["reason"], "statement")
        self.assertEqual(rows[9]["reason"], "output")
        self.assertEqual(rows[-1]["state"]["last_output"], 25)
        self.assertGreater(rows[-1]["state"]["spent"], rows[-1]["state"]["steps"])

    def test_watch_scope_exit_history_and_branch(self):
        rows = exchange("if 1 {let x = 8; print x;}", commands(
            {"op":"watch","name":"x"}, "until-branch", "continue", "continue",
            {"op":"unwatch","name":"x"}, "continue", "history", "back"),
            history=0, status=1)
        self.assertEqual(rows[1]["reason"], "branch")
        self.assertEqual(rows[2]["change"]["new"], 8)
        self.assertEqual(rows[3]["change"]["old"], 8)
        self.assertIsNone(rows[3]["change"]["new"])
        self.assertEqual(rows[6]["events"], [])
        self.assertEqual(rows[7]["reason"], "request-error")

    def test_stop_count_and_worst_case_history(self):
        rows = exchange("print 1;" * 100, commands(
            *[{"op":"break", "pc":i} for i in range(129)],
            {"op":"break", "pc":127}, {"op":"delete","pc":0}, {"op":"break","pc":128},
            "state"), status=1)
        self.assertFalse(rows[128]["ok"])
        self.assertTrue(all(r["ok"] for r in rows[129:]))
        self.assertEqual(rows[-1]["state"]["pc_breakpoints"], list(range(1, 129)))
        program = c.assemble("PUSH -9223372036854775808\n" * 256 + "PRINT\n" * 256 + "HALT")
        rows = exchange(program, commands({"op":"continue","quantum":256},
                                          {"op":"history","count":16}))
        self.assertGreater(len(json.dumps(rows[-1])), 150000)
        self.assertEqual(len(rows[-1]["events"][-1]["after"]), 256)

    def test_output_slice_boundary_and_snapshot(self):
        vm = c.Machine(c.compile_source("print 2; print 4;"), history=20)
        vm.run()
        before = vm.output_slice()
        self.assertEqual(vm.output_count, 2)
        self.assertEqual(vm.output_slice(1, 1), (4,))
        self.assertEqual(vm.output_slice(2), ())
        self.assertEqual(vm.output_slice(1, 0), ())
        for start, count in ((True, 1), (1, False), (0, -1), (0.5, 3), (3, 1)):
            with self.assertRaises(ValueError):
                vm.output_slice(start, count)
        vm.back()
        vm.back()
        self.assertEqual(vm.output_count, 1)
        self.assertEqual(before, (2, 4))
        self.assertEqual(vm.output_slice(), (2,))

    def test_huge_host_limits_fail_before_any_read(self):
        program = c.compile_source("")
        for key in ("limit", "output_limit"):
            for value in (1 << 63, 10 ** 4300):
                incoming, outgoing = BytesIO(commands("step")), BytesIO()
                with self.assertRaisesRegex(ValueError, "signed 64-bit"):
                    c.control_session(program, incoming, outgoing, **{key: value})
                self.assertEqual(incoming.tell(), 0)
                self.assertEqual(outgoing.getvalue(), b"")
            report = exchange(program, commands("state"), **{key: (1 << 63) - 1})
            self.assertEqual(report[0]["state"][key], (1 << 63) - 1)

    def test_closed_client_gets_a_clean_io_exit(self):
        for name in ("examples/gcd.chalk", "examples/count.chalk"):
            with subprocess.Popen([sys.executable, "-B", "-m", "chalkstep", "control", name],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  cwd=ROOT) as child:
                child.stdout.close()
                try:
                    child.stdin.write(commands("quit"))
                    child.stdin.close()
                except BrokenPipeError:
                    pass  # Startup can exit before the parent writes.
                self.assertEqual(child.wait(timeout=30), 2)
                self.assertEqual(child.stderr.read(), b"")

    def test_cli_protocol_ignores_host_stdio_encoding(self):
        for name, expected, seq in (("examples/count.chalk", 1, 0), ("-", 2, 0),
                                    ("examples/gcd.chalk", 0, 1)):
            proc = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "control", name],
                                  input=commands("quit"), capture_output=True, cwd=ROOT, timeout=30,
                                  env={**os.environ, "PYTHONIOENCODING":"utf-16"})
            self.assertEqual(proc.returncode, expected, proc.stderr)
            self.assertTrue(proc.stdout.endswith(b"}\n"))
            self.assertEqual(json.loads(proc.stdout.decode("utf-8"))["seq"], seq)

    def test_cli_startup_and_source_mode(self):
        def cli(*args, stdin=DEMO, status=0):
            proc = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "control", *args],
                                  input=stdin, capture_output=True, cwd=ROOT, timeout=30)
            self.assertEqual(proc.returncode, status, proc.stdout + proc.stderr)
            self.assertEqual(proc.stderr, b"")
            return [json.loads(line) for line in proc.stdout.splitlines()]

        same = c.compile_source(GCD, "examples/gcd.chalk")
        self.assertEqual(cli("examples/gcd.chalk"), exchange(same, DEMO))
        for args, status in [
            (["-"], 2), (["absent.chalk"], 2), (["examples/count.chalk"], 1),
            (["examples/gcd.chalk", "--bytecode"], 1), (["examples/gcd.chalk","--history","65537"], 2),
            (["examples/gcd.chalk","--asm","--optimize"], 2),
        ]:
            rows = cli(*args, status=status)
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]["seq"], rows[0]["reason"]), (0, "startup-error"))
            self.assertIsNone(rows[0]["state"])
        rows = cli("examples/gcd.chalk", "--max-requests", "1", status=1)
        self.assertEqual(rows[-1]["reason"], "limit")
