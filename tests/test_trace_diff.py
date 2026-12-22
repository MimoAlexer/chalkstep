"""Step-level divergence through the host interface and extracted command."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import chalkstep as c
from chalkstep.tracediff import render_diff


ROOT = Path(__file__).resolve().parents[1]
GOOD = "examples/award.chalk"
BAD = "examples/buggy_award.chalk"


def program(file):
    return c.compile_source((ROOT / file).read_text(encoding="utf-8"), file)


class TraceDiffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.good, cls.bad = program(GOOD), program(BAD)

    def test_threshold_and_nonthreshold(self):
        def compare(score, completed, **kwargs):
            return c.trace_diff(self.good, self.bad, inputs={"score":score,"completed":completed}, **kwargs)

        result = compare(75, 1)
        self.assertEqual(result["fields"], ["after"])
        self.assertEqual((result["step"], result["matched"]), (13, 12))
        self.assertEqual([pair["left"]["step"] for pair in result["context"]], [10, 11, 12])
        current = result["current"]
        for side, op, value in (("left","GE",1), ("right","GT",0)):
            row = current[side]
            self.assertEqual((row["pc"], row["op"], row["line"], row["column"]), (12,op,5,23))
            self.assertEqual(row["before"], [75, 75])
            self.assertEqual(row["after"], [value])
        self.assertIn("pc=12  GE  @5:23  [75, 75] -> [1]", render_diff(result))
        self.assertEqual(compare(76, 1)["status"], "agree")
        strict = compare(76, 1, instructions=True)
        self.assertEqual(strict["fields"], ["op"])
        self.assertEqual(strict["step"], 13)
        skipped = compare(75, 0, instructions=True)
        self.assertEqual((skipped["status"], skipped["matched"]), ("agree", 16))

    def test_aliases_source_spans_and_distinct_writes(self):
        left = c.compile_source("// a\nlet a = 1; print a;")
        right = c.compile_source("\nlet some_name = 1; print some_name;", "other")
        self.assertEqual(c.trace_diff(left, right, instructions=True)["status"], "agree")
        a = c.assemble(".slot x\n.slot y\nPUSH 1\nSTORE 0\nHALT")
        b = c.assemble(".slot x\n.slot y\nPUSH 1\nSTORE 1\nHALT")
        report = c.trace_diff(a,b,context=0)
        self.assertEqual(report["context"], [])
        self.assertEqual(report["fields"], ["write"])
        self.assertEqual(report["current"]["right"]["write"], [1, None, 1])
        printed = c.assemble("PUSH 1\nPRINT\nHALT")
        self.assertEqual(c.trace_diff(a,printed)["fields"], ["write", "printed"])

    def test_faults_and_limits(self):
        divide = c.compile_source("print 1/0;")
        modulo = c.compile_source("// another file\nprint 1%0;")
        ok = c.compile_source("print 1+0;")
        matched = c.trace_diff(divide, modulo)
        self.assertEqual((matched["termination"], matched["matched"], matched["step"]), ("fault", 3, 4))
        self.assertEqual(matched["current"]["left"]["error"]["message"], "division by zero")
        self.assertEqual(c.trace_diff(divide,modulo,instructions=True)["fields"], ["op"])
        mismatch = c.trace_diff(divide, ok)
        self.assertEqual(mismatch["fields"], ["termination"])
        self.assertEqual(mismatch["current"]["right"]["after"], [1])
        self.assertIn("division by zero", render_diff(mismatch))
        limiting = c.trace_diff(ok, ok, output_limit=0)
        self.assertEqual((limiting["status"], limiting["reason"]), ("inconclusive", "output limit"))
        loop = c.compile_source("while 1 {}")
        timed = c.trace_diff(loop, loop, limit=2000, context=16)
        self.assertEqual((timed["matched"], timed["step"]), (2000, 2001))
        self.assertEqual(timed["status"], "inconclusive")
        self.assertEqual(len(timed["context"]), 16)
        self.assertEqual(timed["context"][0]["left"]["step"], 1985)
        self.assertIn("instruction limit", render_diff(timed))

    def test_strict_types_and_exact_halt(self):
        program = c.compile_source("")
        end = c.trace_diff(program, program, limit=1)
        self.assertEqual((end["matched"], end["termination"]), (1, "halt"))
        self.assertEqual(end["context"], [])
        for context in (True, False, -1, 17, 2.0, None):
            with self.assertRaises(ValueError):
                c.trace_diff(program, program, context=context)
        with self.assertRaises(TypeError):
            c.trace_diff(program, program, instructions=1)
        with self.assertRaises(c.ChalkError):
            c.trace_diff(self.good, self.bad)

    def test_binary_json_assembly_and_cli_statuses(self):
        def command(*args, status=0, data=b""):
            p = subprocess.run([sys.executable, "-B", "-m", "chalkstep", "trace-diff", *map(str,args)],
                               input=data, capture_output=True, cwd=ROOT, timeout=30)
            self.assertEqual(p.returncode, status, p.stderr + p.stdout)
            self.assertNotIn(b"Traceback", p.stderr)
            return p.stdout
        args = ["--input","completed=1","--input","score=75"]
        text = command(GOOD,BAD,*args,status=1)
        self.assertIn(b"changed fields", text.lower())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "saved file.csb"
            path.write_bytes(c.pack(self.good))
            answer = command(path, "-", "--bytecode", *args, "--json", status=1,
                             data=c.dumps(self.bad).encode())
            self.assertEqual(json.loads(answer)["current"]["right"]["after"], [0])
        asm = command("examples/sum.csa","examples/sum.csa","--input","n=3","--asm")
        self.assertIn(b"agree", asm)
        command(GOOD,BAD,*args,"--limit","12",status=3)
        command(GOOD,BAD,*args,"--context","17",status=2)
        command("-","-",status=2)
        command(GOOD,"examples/stack.chalk",status=2)
