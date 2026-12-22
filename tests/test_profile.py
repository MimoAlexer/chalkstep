"""Profile counts must agree with the visible trace and machine behavior."""
from collections import Counter
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest

from chalkstep import Batch, ChalkError, Machine, Profile, compile_source
from chalkstep.batch import records

ROOT = Path(__file__).resolve().parents[1]
AWARD = (ROOT / "examples/award.chalk").read_text(encoding="utf-8")


class ProfileTests(unittest.TestCase):
    def test_branch_and_statement_denominators(self):
        profile = Profile(compile_source(AWARD))
        self.assertFalse(profile.report()["summary"]["complete"])
        self.assertEqual(profile.run(inputs={"score": 100, "completed": 0}).output, (0,))
        first = profile.report()
        self.assertEqual(first["summary"]["statements_covered"], 5)
        self.assertEqual(first["summary"]["statements_total"], 6)
        self.assertEqual(first["summary"]["outcomes_covered"], 2)
        self.assertEqual(first["summary"]["outcomes_total"], 4)
        self.assertFalse(first["summary"]["complete"])
        self.assertEqual(profile.run(inputs={"score": 60, "completed": 1}).output, (0,))
        self.assertEqual(profile.run(inputs={"score": 92, "completed": 1}).output, (1,))
        report = profile.report()
        self.assertTrue(report["summary"]["complete"])
        self.assertEqual(report["summary"]["completed"], 3)
        self.assertEqual([(b["zero"], b["nonzero"]) for b in report["branches"]],
                         [(1, 2), (2, 1)])
        self.assertEqual([s["hits"] for s in report["statements"]], [3, 3, 3, 3, 1, 3])
        self.assertEqual(report["slots"][0]["reads"], 2)
        self.assertEqual(report["slots"][0]["writes"], 3)
        self.assertEqual(first["summary"]["runs"], 1)
        first["pc_hits"][0] = 123
        self.assertEqual(profile.report()["pc_hits"][0], 3)

    def test_same_target_still_has_two_outcomes(self):
        profile = Profile(compile_source("input x; if x {}"))
        profile.run(inputs={"x": 0})
        profile.run(inputs={"x": -1})
        b, = profile.report()["branches"]
        self.assertEqual(b["target"], b["fallthrough"])
        self.assertEqual((b["zero"], b["nonzero"]), (1, 1))

    def test_faults_keep_only_committed_instructions(self):
        profile = Profile(compile_source("print 6 / 0;"))
        with self.assertRaises(ChalkError):
            profile.run()
        report = profile.report()
        self.assertEqual(report["summary"]["runs"], 1)
        self.assertEqual(report["summary"]["completed"], 0)
        self.assertEqual(report["summary"]["steps"], 3)
        self.assertEqual(report["opcodes"]["DIV"], 0)
        self.assertEqual(report["opcodes"]["PUSH"], 2)
        self.assertEqual(report["summary"]["peak_stack"], 2)

    def test_counts_match_independent_replay(self):
        source = (ROOT / "examples/primes.chalk").read_text(encoding="utf-8")
        program = compile_source(source)
        profile = Profile(program)
        result = profile.run()
        events = list(Machine(program).trace())
        report = profile.report()
        self.assertEqual(report["summary"]["steps"], result.steps)
        self.assertEqual(report["opcodes"], dict(Counter(e.op for e in events)))
        self.assertEqual(report["pc_hits"], [sum(e.pc == i for e in events)
                                             for i in range(len(program.code))])
        self.assertEqual(report["summary"]["peak_stack"], max(len(e.after) for e in events))

    def test_aggregate_stream_isolates_input_and_runtime_faults(self):
        program = compile_source("input n; print 6 / n;")
        profile = Profile(program)
        batch = Batch(program, profile=profile)
        rows = list(records(batch, io.BytesIO(b'{}\n{"n":0}\n{"n":2}\n')))
        summary = profile.report()["summary"]
        self.assertEqual((summary["runs"], summary["completed"]), (2, 1))
        self.assertEqual(summary["steps"], sum(row["steps"] for row in rows))
        self.assertEqual(rows[-1]["output"], (3,))
        with self.assertRaises(ValueError):
            Batch(compile_source("print 1;"), profile=profile)
        vm = Machine(program, inputs={"n": 1})
        vm.step()
        with self.assertRaises(ValueError):
            profile.measure(vm)

    def test_coverage_cli_gate_and_json(self):
        def cli(*args, expected=0, source=""):
            proc = subprocess.run([sys.executable, "-m", "chalkstep", "profile", *args],
                                  cwd=ROOT, input=source, text=True, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, expected, (proc.stdout, proc.stderr))
            return proc.stdout
        output = cli("examples/award.chalk", "--cases", "examples/awards.jsonl",
                     "--require-complete")
        self.assertIn("Statements  6/6", output)
        self.assertIn("Branch outcomes  4/4", output)
        partial = cli("examples/award.chalk", "--input", "score=100", "--input", "completed=0",
                      "--require-complete", "--json", expected=3)
        self.assertFalse(json.loads(partial)["summary"]["complete"])
        fault = cli("-", "--json", "--require-complete", source="assert 0;", expected=1)
        self.assertEqual(json.loads(fault)["errors"][0]["phase"], "runtime")
        cli("-", "--cases", "-", expected=2)
        cli("examples/award.chalk", "--cases", "examples/awards.jsonl",
            "--input", "score=1", expected=2)
