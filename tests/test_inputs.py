"""Host data must remain inert, deterministic and local to a run."""
from pathlib import Path
from math import gcd
import json
import random
import unittest

from chalkstep import ChalkError, Machine, Span, compile_source, dumps, interpret, loads, run, verify

GCD = (Path(__file__).resolve().parents[1] / "examples/gcd_inputs.chalk").read_text(encoding="utf-8")


class Inputs(unittest.TestCase):
    def test_compiled_once_many_bindings(self):
        program = loads(dumps(compile_source(GCD)))
        self.assertEqual(program.inputs, ("a", "b"))
        vm = Machine(program, inputs={"a": 1, "b": 1})
        rng = random.Random(4923)
        for _ in range(100):
            a, b = rng.getrandbits(62), rng.getrandbits(62)
            inputs = {"a": a, "b": b}
            vm.restart(inputs=inputs)
            self.assertEqual(vm.output, ())
            result = vm.run()
            self.assertEqual(result.output, (gcd(a, b),))
            self.assertEqual(result, run(GCD, inputs=inputs))
            ref = interpret(GCD, inputs=inputs)
            self.assertEqual((ref.output, ref.globals), (result.output, result.globals))
            self.assertEqual(inputs, {"a": a, "b": b})

    def test_binding_is_atomic_and_ignores_later_host_edits(self):
        data = {"x": 0}
        m = Machine(compile_source("input x; x = x + 1; print x;"), inputs=data)
        data["x"] = 99
        m.inputs["x"] = 42
        self.assertEqual(m.run().output, (1,))
        with self.assertRaises(ChalkError):
            m.restart(inputs={"x": True})
        self.assertTrue(m.halted)
        self.assertEqual(m.output, (1,))
        m.restart()
        self.assertEqual(m.inputs, {"x": 0})
        self.assertEqual(m.run().output, (1,))

    def test_input_positions_and_proof(self):
        text = "input x;\nprint x;"
        program = compile_source(text)
        site = next(i for i, ins in enumerate(program.code) if ins.op == "INPUT")
        self.assertEqual(program.code[site].span, Span(6, 7))
        self.assertEqual(verify(program).initialized[site + 1], 1)
        vm = Machine(program, inputs={"x": 0})
        vm.add_breakpoint(1)
        vm.add_breakpoint(2)
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.variables, {})
        self.assertEqual(vm.step().op, "MARK")
        self.assertEqual(vm.step().write, (0, None, 0))
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.variables, {"x": 0})

    def test_only_plain_data_crosses_the_boundary(self):
        class Impostor(int):
            def __int__(self):
                raise AssertionError("a conversion method was called")

        class CustomMap(dict):
            def __iter__(self):
                raise AssertionError("a mapping method was called")

        for bad in ({}, {"x": True}, {"x": 2**63}, {"x": -(2**63) - 1},
                    {"x": 0.0}, {"x": False}, {"x": 1, "extra": 0}, {"x": None},
                    {"x": "1"}, {3: 1}, {"x": Impostor(1)}, CustomMap(x=1), [1]):
            for engine in (run, interpret):
                with self.assertRaises(ChalkError) as caught:
                    engine("input x; print x;", inputs=bad)
                self.assertEqual(caught.exception.phase, "input")
        for good in (0, 2**63 - 1, -(2**63)):
            self.assertEqual(run("input x; print x;", inputs={"x": good}).output, (good,))

    def test_input_is_contextual_and_top_level(self):
        self.assertEqual(run("let input = 1; input = input + 1; print input;").output, (2,))
        self.assertEqual(run("input input; print input;", inputs={"input": 10}).output, (10,))
        self.assertEqual(run("input x; { let x = x + 1; print x; } print x;",
                             inputs={"x": 9}).output, (10, 9))
        for bad in ("{ input x; }", "print 2; input x;", "input x; input x;",
                    "input x; let x = 3;", "while 0 { input x; }"):
            for engine in (run, interpret):
                with self.assertRaises(ChalkError) as caught:
                    engine(bad)
                self.assertIn(caught.exception.phase, {"resolve", "parse"})

    def test_malformed_input_points_to_the_expected_name(self):
        for source in ("input 3;", "input if;", "input ;"):
            with self.assertRaisesRegex(ChalkError, "identifier") as caught:
                compile_source(source)
            self.assertEqual(caught.exception.span.start, 6)

    def test_format_compatibility_and_rejections(self):
        original = dumps(compile_source("let input = 2; print input;"))
        self.assertEqual(json.loads(original)["format"], "chalkstep/1")
        self.assertEqual(Machine(loads(original)).run().output, (2,))
        data = json.loads(dumps(compile_source("input x; input y; print x + y;")))
        self.assertEqual(data["format"], "chalkstep/2")
        for override in ({"format": "chalkstep/1"}, {"slots": ["x", "x"]}):
            with self.assertRaises(ChalkError):
                loads(json.dumps(data | override))
        data["code"][1][1] = True
        with self.assertRaises(ChalkError):
            loads(json.dumps(data))
