"""A line invariant should fail at a real, replayable state."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

import chalkstep as c
from chalkstep.__main__ import main


TILES = Path(__file__).resolve().parents[1] / "examples/tiles.chalk"
SOURCE = TILES.read_text(encoding="utf-8")


def cli(*args):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(["invariant", str(TILES), "8", *map(str, args)])
    return code, out.getvalue(), err.getvalue()


class InvariantTests(unittest.TestCase):
    def test_triangular_number_of_loop_tests_includes_exit(self):
        for optimized in (False, True):
            program = c.compile_source(SOURCE, optimize=optimized)
            data = c.check_invariant(program, 8, "total == row * 75", {"rows": (0, 10)}, session=True)
            self.assertEqual((data["status"], data["checks"], data["observed_cases"]), ("holds", 66, 11))
            self.assertEqual((data["completed"], data["cases"]), (11, 11))
            self.assertIsNone(data["witness"])
            self.assertNotIn("session", data)
            self.assertEqual(data["steps"], sum(c.Machine(program, inputs={"rows": n}).run().steps
                                                for n in range(11)))
            wrong = c.check_invariant(program, 8, "row < rows", {"rows": (1, 10)}, session=True)
            self.assertEqual((wrong["status"], wrong["checks"]), ("counterexample", 2))
            witness = wrong["witness"]
            self.assertEqual((witness["inputs"], witness["hit"]), ({"rows": 1}, 2))
            vm = c.restore_session(wrong["session"])
            self.assertEqual((vm.pc, vm.steps+1, vm.variables),
                             (witness["pc"], witness["step"], witness["variables"]))
            self.assertEqual(vm.inspect("row < rows"), 0)
            self.assertEqual(vm.breakpoints, frozenset({8}))
            self.assertEqual(vm.resume(), "halt")
            self.assertEqual(vm.output, (75,))

    def test_undefined_unreached_and_guest_fault(self):
        program = c.compile_source("input n;\nif n {\nprint 1/n;\n}\nprint n;")
        never = c.check_invariant(program, 3, "n", {"n": (0, 0)})
        self.assertEqual((never["status"], never["checks"]), ("unreached", 0))
        some = c.check_invariant(program, 3, "n", {"n": (-1, 1)})
        self.assertEqual((some["status"], some["observed_cases"], some["checks"]), ("holds", 2, 2))
        for line, expr in ((1, "n"), (2, "1/n")):
            bad = c.check_invariant(program, line, expr, {"n": (0, 1)}, session=True)
            self.assertEqual((bad["status"], bad["checks"]), ("undefined", 1))
            self.assertIsNone(bad["fault"])
            self.assertIn("message", bad["expression_error"])
            self.assertEqual(c.restore_session(bad["session"]).variables, bad["witness"]["variables"])
        fail = c.compile_source("let x=0;\nprint 1/x;")
        actual = c.check_invariant(fail, 2, "!x", {}, session=True)
        self.assertEqual((actual["status"], actual["fault"]["op"]), ("fault", "DIV"))
        self.assertIsNone(actual.get("expression_error"))
        stopped = c.restore_session(actual["session"])
        self.assertEqual(stopped.stack, (1, 0))
        with self.assertRaises(c.ChalkError):
            stopped.step()

    def test_precise_independent_budgets(self):
        program = c.compile_source("input x;\nprint x;")
        domains = {"x": (0, 1)}
        one = c.Machine(program, inputs={"x": 0}).run().steps
        exact = c.check_invariant(program, 2, "1", domains, total_limit=2*one, max_checks=2)
        self.assertEqual((exact["status"], exact["checks"]), ("holds", 2))
        for bounds, checks, completed, reason in (
            ({"limit": 1}, 0, 0, "per-run step limit"),
            ({"total_limit": one}, 1, 1, "shared step limit"),
            ({"total_limit": 2*one-1}, 2, 1, "shared step limit"),
            ({"output_limit": 0}, 1, 0, "output limit 0 reached"),
            ({"max_checks": 1}, 1, 1, "predicate check limit"),
        ):
            with self.subTest(bounds=bounds):
                result = c.check_invariant(program, 2, "1", domains, session=True, **bounds)
                self.assertEqual((result["status"], result["reason"]), ("inconclusive", reason))
                self.assertEqual((result["checks"], result["completed"]), (checks, completed))
                self.assertNotIn("session", result)

    def test_cli_new_destination_and_json(self):
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "a stop.json"
            options = ("--range", "rows=1..10", "--json", "--save-session", destination)
            good = cli("total == row * 75", *options)
            self.assertEqual((good[0], json.loads(good[1])["checks"]), (0, 65))
            self.assertFalse(destination.exists())
            code, stdout, stderr = cli("row < rows", *options)
            self.assertEqual((code, stderr), (1, ""))
            status = json.loads(stdout)
            self.assertNotIn("session", status)
            self.assertEqual(status["saved"], str(destination))
            before = destination.read_bytes()
            self.assertEqual(c.restore_session(before.decode()).inspect("row"), 1)
            self.assertEqual(cli("0", *options)[0], 2)
            self.assertEqual(before, destination.read_bytes())
        self.assertEqual(cli("1", "--range", "rows=1", "--limit", "1")[0], 3)
        self.assertIn("counterexample", cli("0", "--range", "rows=1")[1])
        self.assertEqual(cli("row=1", "--range", "rows=1")[0], 2)
        self.assertEqual(cli("1", "--range", "rows=1..5000")[0], 2)

    def test_invalid_config_rejected(self):
        program = c.compile_source("print 3;")
        for bad in (0, True, 65537):
            with self.assertRaises(ValueError):
                c.check_invariant(program, 1, "1", {}, max_checks=bad)
        with self.assertRaises(TypeError):
            c.check_invariant(program, 1, "1", {}, session=1)
        with self.assertRaises(ValueError):
            c.check_invariant(program, 2, "1", {})
