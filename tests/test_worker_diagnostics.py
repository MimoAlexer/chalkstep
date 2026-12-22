"""Diagnostics travel between trusted Python workers without losing evidence."""
from copy import deepcopy
from multiprocessing.reduction import ForkingPickler
import unittest

import chalkstep as c
from chalkstep.syntax import Expected, UnboundName


class WorkerDiagnostics(unittest.TestCase):
    def test_copy_and_worker_transport_keep_details(self):
        source = "fn f(n) = 42 / n;\nfn g(n) = f(n);\nprint g(0);"
        for kind, operation in (
            (c.ChalkError, lambda: c.run(source)),
            (c.ChalkError, lambda: c.interpret(source)),
            (c.OutputLimit, lambda: c.run("print 7;\nprint 9;", output_limit=1)),
            (c.VerificationError, lambda: c.assemble("PUSH 1\nADD\nHALT")),
            (Expected, lambda: c.compile_source("print 1")),
            (UnboundName, lambda: c.compile_source("let total = 7; print toatl;")),
            (c.InputMismatch, lambda: c.run("input n;", inputs={"m": 1})),
        ):
            with self.subTest(kind=kind):
                with self.assertRaises(kind) as caught:
                    operation()
                original = caught.exception
                # Only bytes produced in this process from our own fixture.
                wire = ForkingPickler.dumps(original)
                for copy in (deepcopy(original), ForkingPickler.loads(wire)):
                    self.assertIsNot(copy, original)
                    self.assertIs(type(copy), kind)
                    self.assertEqual(copy.args, original.args)
                    self.assertEqual(copy.render(), original.render())
                    self.assertEqual(copy.calls, original.calls)
                    self.assertEqual(vars(copy).keys(), vars(original).keys())
                    for name, value in vars(original).items():
                        if name != "source_map":
                            self.assertEqual(getattr(copy, name), value)
                    if kind is c.VerificationError:
                        self.assertEqual(copy.evidence(), original.evidence())
                    if kind is c.ChalkError:
                        self.assertEqual([call.name for call in copy.calls], ["g", "f"])
