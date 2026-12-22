"""Discover a program's full input set without changing recorded errors."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

import chalkstep as c
from chalkstep.__main__ import main


ROOT = Path(__file__).resolve().parents[1]
PROGRAM = ROOT / "examples/gcd_inputs.chalk"


def cli(action, *options):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main([action, str(PROGRAM), *options])
    return code, out.getvalue(), err.getvalue()


class Guidance(unittest.TestCase):
    def test_discovery_and_flags(self):
        self.assertIn("inputs  a, b\n", cli("check")[1])
        self.assertEqual(json.loads(cli("check", "--json")[1])["inputs"], ["a", "b"])
        for options in ([], ["--reference"], ["--optimize"]):
            code, out, err = cli("run", *options)
            self.assertEqual((code, out), (1, ""))
            self.assertIn("missing input 'a'", err)
            self.assertIn("--input a=0 --input b=0", err)
            code, out, err = cli("run", "--input", "a=270", "--input", "c=9", *options)
            self.assertIn("--input b=0", err)
            self.assertNotIn("--input a=0", err)
            self.assertIn("remove unexpected inputs  'c'", err)
            self.assertEqual(cli("run", "--input", "a=270", "--input", "b=192", *options),
                             (0, "6\n", ""))

    def test_order_precise_span_and_rollback(self):
        source = "input z; input c; input a; print a;"
        values = {"x": 5, "c": 2, "b": 1}
        for engine in (c.run, c.interpret):
            with self.assertRaises(c.InputMismatch) as cm:
                engine(source, inputs=values)
            err = cm.exception
            self.assertEqual((err.phase, err.message, err.span),
                             ("input", "missing input 'z'", c.Span(6, 7)))
            self.assertEqual((err.missing, err.unexpected), (("z", "a"), ("x", "b")))
        vm = c.Machine(c.compile_source(source), inputs={"z": 7, "c": 2, "a": 5})
        vm.run()
        with self.assertRaises(c.InputMismatch) as cm:
            vm.restart(inputs={**vm.inputs, "qq": 2})
        self.assertEqual((cm.exception.missing, cm.exception.unexpected), ((), ("qq",)))
        self.assertTrue(vm.halted)
        self.assertEqual(vm.output, (5,))

    def test_trace_is_valid_single_record(self):
        status, out, error = cli("run", "--trace")
        self.assertEqual((status, out), (1, ""))
        self.assertEqual(json.loads(error)["error"]["message"], "missing input 'a'")
