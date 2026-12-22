"""Replay the recorded JSON data against VM events, with strict type checks."""
from io import BytesIO, StringIO
import json
from pathlib import Path
import subprocess
import sys
import unittest

from chalkstep import Machine, check_trace, compile_source, trace_record
from chalkstep.tracecheck import MAX_TRACE_LINE

ROOT = Path(__file__).resolve().parents[1]


def record(program, **options):
    return [trace_record(row) for row in Machine(program, **options).trace()]


def lines(rows):
    return "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)


class TraceChecks(unittest.TestCase):
    def test_stream_and_prefix_contract(self):
        vm = compile_source("let x=1; x=x+1; print x;")
        events = record(vm)
        data = lines(events)
        for text in (data, data.rstrip(), data.encode(), StringIO(data), BytesIO(data.encode()),
                     data.replace("\n", "\r\n")):
            check = check_trace(vm, text)
            self.assertEqual(check.report(), dict(ok=True, termination="halt",
                             records=len(events), steps=len(events), prints=1,
                             max_stack=2, issue=None))
        for length in range(len(events)):
            prefix = lines(events[:length])
            self.assertFalse(check_trace(vm, prefix).ok)
            allowed = check_trace(vm, prefix, allow_prefix=True)
            self.assertEqual(allowed.ok, length > 0)
            self.assertEqual(allowed.steps, length)
            if length:
                self.assertEqual(allowed.termination, "prefix")
        self.assertEqual(check_trace(vm, data, allow_prefix=True).termination, "halt")
        after = check_trace(vm, data + "{}\n", allow_prefix=True)
        self.assertEqual((after.ok, after.issue.record), (False, len(events)+1))
        with self.assertRaises(TypeError):
            check_trace(vm, data, allow_prefix=1)
        with self.assertRaises(TypeError):
            check_trace(vm, iter(()))

    def test_every_event_field_and_64_bit_integer_strictness(self):
        program = compile_source("input n; let x = n + 3; print x;")
        inputs = {"n": 9007199254740993}
        rows = record(program, inputs=inputs)
        self.assertTrue(check_trace(program, lines(rows), inputs=inputs).ok)
        for pos, row in enumerate(rows):
            for key, val in row.items():
                invalid = row | {key: False if val == 0 else True}
                replaced = rows[:pos] + [invalid] + rows[pos+1:]
                check = check_trace(program, lines(replaced), inputs=inputs)
                self.assertFalse(check.ok)
                self.assertEqual(check.issue.record, pos+1)
                self.assertEqual(check.issue.field, key)
                self.assertEqual(check.steps, pos)
        # Above 2**53 adjacent integers must remain distinguishable.
        changed = check_trace(program, lines(rows), inputs={"n": inputs["n"]-1})
        self.assertEqual(changed.issue.field, "write[2]")
        self.assertIn("9007199254740993", changed.issue.message)

    def test_first_mismatch_stops_reading(self):
        program = compile_source("print 7 - 2 * 3;\n")
        text = (ROOT / "examples/stack_mistake.jsonl").read_bytes()
        stream = BytesIO(text + b"not another record\n")
        mismatch = check_trace(program, stream)
        self.assertEqual((mismatch.records, mismatch.steps, mismatch.max_stack), (4, 4, 3))
        self.assertEqual(mismatch.issue.record, 5)
        self.assertEqual(mismatch.issue.pc, 4)
        self.assertEqual((mismatch.issue.line, mismatch.issue.column), (1, 13))
        self.assertEqual(mismatch.issue.field, "after[1]")
        self.assertEqual(stream.readline(), b"not another record\n")
        self.assertIn("expected 6, got 5", mismatch.render())

    def test_malformed_oversized_and_nested_records(self):
        program = compile_source("print 7;")
        event = record(program)[0]
        bad = (
            '{"step":1,"step":1}', "null", "", "{", "[", "\n", b"\xff", "[]",
            "{" + '"x":' + "7"*4096 + "}", '{"x":NaN}', '{"step":1.0}', "\ud800",
            "["*5000 + "]"*5000, json.dumps(event | {"x": 1}),
            json.dumps(event | {"before": [False]}),
            json.dumps(event | {"step": {"x": [None]}}),
            json.dumps(event | {"op": "\x1b[2J\n\ud800"}),
            json.dumps(event | {"op": "x"*4096}), " "*MAX_TRACE_LINE + "\n",
            "λ"*(MAX_TRACE_LINE//2 + 1),
        )
        for text in bad:
            issue = check_trace(program, text, allow_prefix=True).issue
            self.assertEqual(issue.record, 1)
            self.assertLess(len(issue.message), 200)
            self.assertTrue(issue.message.isprintable())
        stream = BytesIO(b"x" * (MAX_TRACE_LINE + 100))
        issue = check_trace(program, stream).issue
        self.assertIn("32 KiB", issue.message)
        self.assertEqual(stream.tell(), MAX_TRACE_LINE+1)

    def test_matches_runtime_and_budget_fault_rows_from_cli(self):
        for source, limit, phase in (("print 2; assert 0;", 100, "runtime"),
                                     ("while 1 {}", 8, "limit")):
            proc = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "run", "-",
                                   "--trace", "--limit", str(limit)],
                                  cwd=ROOT, text=True, input=source, capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, 1)
            program = compile_source(source, "<stdin>")
            report = check_trace(program, proc.stderr, limit=limit)
            self.assertTrue(report.ok)
            self.assertEqual(report.termination, phase)
            self.assertEqual(report.records, report.steps+1)
            self.assertEqual(report.prints, int(phase == "runtime"))
            rows = [json.loads(s) for s in proc.stderr.splitlines()]
            rows[-1]["error"]["column"] += 1
            changed = check_trace(program, lines(rows), limit=limit)
            self.assertEqual(changed.issue.field, "error.column")
            self.assertEqual(changed.steps, report.steps)
            self.assertFalse(check_trace(program, proc.stderr + "\n", limit=limit).ok)

    def test_cli_optimized_and_nonsharing_stdin(self):
        def call(*args, data="", status=0):
            result = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *args],
                                    cwd=ROOT, input=data, text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, status, (result.stdout, result.stderr))
            return result
        example = "examples/stack.chalk"
        trace = call("run", example, "--optimize", "--trace").stderr
        report = call("check-trace", example, "-", "--optimize", "--json", data=trace)
        self.assertEqual(json.loads(report.stdout)["steps"], 4)
        different = call("check-trace", example, "-", data=trace, status=1)
        self.assertIn("trace record 2", different.stdout)
        call("check-trace", "-", "-", status=2)
