"""The same compiled program runs with independent, resource-bounded inputs."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chalkstep import Batch, ChalkError, Machine, compile_source
from chalkstep.batch import MAX_CASES, MAX_ROW, records
from chalkstep.model import Instruction, MAX_STACK, Program, Span


ROOT = Path(__file__).resolve().parents[1]
PAIR = "examples/gcd_inputs.chalk"


class BatchTests(unittest.TestCase):
    def test_budget_charges_actual_steps_including_failed_cases(self):
        p = compile_source("input x; print 6 / x;")
        batch = Batch(p, limit=10, total_limit=14)
        with self.assertRaises(ChalkError):
            batch.execute({})
        self.assertEqual(batch.remaining, 14)
        with self.assertRaises(ChalkError):
            batch.execute({"x": 0})
        self.assertEqual(batch.remaining, 9)
        self.assertEqual(batch.execute({"x": -2}).output, (-3,))
        self.assertEqual(batch.remaining, 1)
        with self.assertRaises(ChalkError) as error:
            batch.execute({"x": 1})
        self.assertEqual(error.exception.phase, "limit")
        self.assertEqual(batch.remaining, 0)
        with self.assertRaisesRegex(ChalkError, "exhausted"):
            batch.execute({"x": 1})
        self.assertEqual(batch.attempts, 4)

    def test_case_failure_does_not_contaminate_later_cases(self):
        p = compile_source("input x; print x; while x {}")
        batch = Batch(p, limit=20)
        with self.assertRaisesRegex(ChalkError, "limit"):
            batch.execute({"x": 1})
        self.assertEqual(batch.execute({"x": 0}).output, (0,))
        self.assertEqual(batch.remaining, 1_000_000 - 20 - 9)

    def test_row_schema_invalid_input_and_recovery(self):
        batch = Batch(compile_source("input x; print x;"))
        bad = [b'{"x":1,"x":2}', b'{"x":1.0}', b'{"x":true}', b'{"x":null}', b'[]',
               b'null', b'', b'\xff', b'{"x":1e0}', b'{"x":NaN}', b'{}', b'{"y":0}',
               b'{"x":' + b'9' * 5000 + b'}', b'[' * 5000 + b']' * 5000]
        rows = list(records(batch, io.BytesIO(b"\n".join([*bad, b'{"x":-3}']))))
        self.assertEqual(len(rows), len(bad) + 1)
        for row in rows[:-1]:
            self.assertEqual(row["error"]["phase"], "input")
            self.assertEqual(row["steps"], 0)
        self.assertEqual(rows[-1]["output"], (-3,))

    def test_bounded_line_and_row_count(self):
        p = compile_source("")
        rows = list(records(Batch(p), io.BytesIO(b" " * MAX_ROW + b"x\n{}\n")))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["error"]["phase"], "limit")
        rows = list(records(Batch(p), io.BytesIO(b"{}\n" * (MAX_CASES + 10))))
        self.assertEqual(len(rows), MAX_CASES + 1)
        self.assertEqual(rows[-1]["error"]["phase"], "limit")

    def test_stack_bound(self):
        def make(n):
            def op(name, arg=None):
                return Instruction(name, arg, Span(0, 0))
            return Program("", (op("PUSH", 0),) * n + (op("PRINT"),) * n + (op("HALT"),), ())
        self.assertEqual(len(Machine(make(MAX_STACK)).run().output), MAX_STACK)
        with self.assertRaisesRegex(ChalkError, "operand stack"):
            Machine(make(MAX_STACK + 1))


class InputCli(unittest.TestCase):
    def call(self, *args, status=0, stdin=""):
        proc = subprocess.run([sys.executable, "-m", "chalkstep", *map(str, args)],
                              capture_output=True, text=True, cwd=ROOT, input=stdin, timeout=15)
        self.assertEqual(proc.returncode, status, (proc.stderr, proc.stdout))
        self.assertNotIn("Traceback", proc.stderr)
        return proc

    def test_explicit_bindings_in_both_engines_and_bytecode(self):
        flags = ["--input", "a=1071", "--input", "b=462"]
        for extra in [[], ["--reference"]]:
            self.assertEqual(self.call("run", PAIR, *flags, *extra).stdout, "21\n")
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "pair.chb"
            self.call("compile", PAIR, "-o", target)
            self.assertEqual(self.call("exec", target, *flags).stdout, "21\n")
            self.assertEqual(self.call("debug", target, "--bytecode", *flags,
                                       stdin="continue\n").stdout, "21\n")
            rows = self.call("batch", target, "examples/pairs.jsonl", "--bytecode").stdout
            self.assertEqual([json.loads(r)["output"] for r in rows.splitlines()],
                             [[21], [6], [13], [1]])

    def test_batch_stdin_mixed_failures_and_total_limit(self):
        proc = self.call("batch", PAIR, "-", status=1,
                         stdin='{"a":-1,"b":1}\n{}\n{"a":18,"b":12}\n')
        self.assertEqual(proc.stderr, "")
        rows = [json.loads(row) for row in proc.stdout.splitlines()]
        self.assertEqual([r["case"] for r in rows], [1, 2, 3])
        self.assertEqual([r["error"]["phase"] for r in rows[:2]], ["runtime", "input"])
        self.assertEqual(rows[-1]["output"], [6])
        limited = self.call("batch", PAIR, "examples/pairs.jsonl", "--total-limit", 3, status=1)
        results = [json.loads(row) for row in limited.stdout.splitlines()]
        self.assertEqual([r["steps"] for r in results], [3, 0])
        self.assertEqual(results[-1]["error"]["phase"], "limit")

    def test_rejections(self):
        self.call("run", PAIR, status=1)
        for value in ("x=1a", "1=2", "x", "x=+1.5", "x=9223372036854775808"):
            self.call("run", PAIR, "--input", value, status=2)
        self.call("run", PAIR, "--input", "a=1", "--input", "a=2", status=2)
        self.call("batch", "-", "-", status=2)
        issue = self.call("run", PAIR, "--input", "a=9223372036854775808",
                          "--trace", status=2)
        self.assertEqual(json.loads(issue.stderr)["error"]["phase"], "usage")
