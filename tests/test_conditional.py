"""Lazy selection across tooling, coverage, stack verification and pure functions."""
import json
from pathlib import Path
import random
import subprocess
import sys
import unittest

import chalkstep as c


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = (ROOT / "examples/shares.chalk").read_text(encoding="utf-8")
CASES = (ROOT / "examples/shares.tests.json").read_text(encoding="utf-8")


class ConditionalTests(unittest.TestCase):
    def test_spans_join_and_selected_result(self):
        source = "input x; print 7 + (x ? 36 : -9);"
        program = c.compile_source(source)
        proof = c.verify(program)
        jumps = {i.op: pc for pc, i in enumerate(program.code) if i.op in ("JZ", "JUMP")}
        for op, text in (("JZ", "?"), ("JUMP", ":")):
            self.assertEqual(program.code[jumps[op]].span,
                             c.Span(source.index(text), source.index(text) + 1))
        join = program.code[jumps["JUMP"]].arg
        self.assertEqual(program.code[join].op, "ADD")
        self.assertEqual(proof.heights[join], 2)
        self.assertEqual(proof.max_stack, 2)
        for x, value in ((0, -2), (-4, 43)):
            vm = c.Machine(c.unpack(c.pack(program)), inputs={"x": x}, history=40)
            self.assertEqual(vm.run_to_branch(), "branch")
            self.assertEqual(vm.stack, (7,))
            self.assertEqual(vm.run().output, (value,))
            self.assertEqual(c.interpret(source, inputs={"x": x}).output, (value,))

    def test_static_and_dynamic_failures(self):
        for source in ("print 1 ? 2;", "print 1 ? : 3;", "print 1 ? 2 : ;",
                       "print ? 1 : 2;", "print 1 : 2;", "print 1 ? 2 : 3 : 4;"):
            with self.assertRaises(c.ChalkError) as caught:
                c.compile_source(source)
            self.assertEqual(caught.exception.phase, "parse")
        for source in ("print 1 ? 7 : missing;", "fn f(x) = 0 ? f(x) : 1; print f(2);",
                       "print 0 ? missing(9) : 1;"):
            with self.assertRaises(c.ChalkError) as caught:
                c.compile_source(source, optimize=True)
            self.assertEqual(caught.exception.phase, "resolve")
        for text in ("1 ? " * 110 + "0" + " : 7" * 110, "0 ? 1 : " * 110 + "3"):
            with self.assertRaises(c.ChalkError) as caught:
                c.compile_source("print " + text + ";")
            self.assertEqual(caught.exception.phase, "limit")

    def test_optimizer_drops_only_a_provably_skipped_arm(self):
        source = "print (2 - 2) ? 1 / 0 : -11;"
        compared = c.compare_optimization(source)
        info = compared.report()
        self.assertEqual([r["replacement"] for r in info["rewrites"] if r["rule"] == "conditional"],
                         ["false arm"])
        self.assertLess(info["instructions_after"], info["instructions_before"])
        self.assertEqual(c.Machine(compared.optimized).run().output, (-11,))
        self.assertNotIn("DIV", [i.op for i in compared.optimized.code])
        self.assertFalse(any(w.code == "zero-divisor" for w in c.lint(source)))
        source = "input n; print n ? 1 / 0 : n;"
        self.assertTrue(any(w.code == "zero-divisor" for w in c.lint(source)))
        for source in ("print 1 / 0 ? 4 : 4;", "print 1 ? 6 / 0 : 2;"):
            with self.assertRaises(c.ChalkError) as caught:
                c.Machine(c.compile_source(source, optimize=True)).run()
            self.assertEqual(caught.exception.span.start, source.index("/"))

    def test_tree_format_and_rename_follow_both_branches(self):
        source = "input x;print x?x+1:x-1;"
        self.assertEqual(c.format_source(source), "input x;\nprint x ? x + 1 : x - 1;\n")
        renamed = c.rename(source, 1, 7, "take")
        self.assertEqual(renamed, "input take;print take?take+1:take-1;")
        index = c.SourceIndex(source)
        self.assertEqual(len(index.find(1, 7).uses), 3)
        tree = c.SyntaxTree("print (1 ? 2 : 3 ? 4 : 5);")
        first, second = [n for n in tree.nodes if n.kind == "conditional"]
        self.assertEqual([n.role for n in tree.nodes if n.parent == first.id], ["test", "true", "false"])
        self.assertEqual((first.value, second.role), ("?:", "false"))
        self.assertEqual(tree.path(1, first.column)[-1], first)
        self.assertEqual([t.kind for t in c.scan(source) if t.kind in ("?", ":")], ["?", ":"])

    def test_shared_calls_and_profile(self):
        program = c.compile_source(EXAMPLE)
        for optimized in (True, False):
            p = c.compile_source(EXAMPLE, optimize=optimized)
            report = c.run_suite(p, CASES)
            self.assertEqual(report["summary"]["passed"], 6)
            self.assertTrue(report["coverage"]["complete"])
        profile = c.Profile(program)
        for n in (3, -3, 0):
            profile.run(inputs={"amount":17,"parts":n})
        branches = profile.report()["branches"]
        self.assertEqual(len(branches), 3)
        self.assertTrue(all(b["zero"] and b["nonzero"] for b in branches))
        self.assertEqual([EXAMPLE[b["start"]:b["end"]] for b in branches], ["?"] * 3)
        vm = c.Machine(program, inputs={"amount":17,"parts":0}, history=64)
        vm.add_breakpoint(2)
        self.assertEqual(vm.resume(), "breakpoint")
        self.assertEqual(vm.inspect("d ? n / d : 41"), 41)
        self.assertEqual(vm.finish(), "return")
        self.assertEqual(vm.stack, (0,))
        self.assertEqual(vm.run().output, (0, 0))
        self.assertNotIn("DIV", [e.op for e in vm.recent(64)])

    def test_operator_survey_checks_each_branch(self):
        source = "input x; print x ? x + 1 : x - 1;"
        suite = json.dumps({"format":"chalkstep-tests/1", "cases":[
            {"name":"true", "inputs":{"x":3}, "output":[4]},
            {"name":"false", "inputs":{"x":0}, "output":[-1]},
        ]})
        report = c.mutate(source, suite)
        self.assertEqual([m["original"] for m in report["mutants"]], ["+", "-"])

    def test_generated_choice_trees_against_independent_integer_results(self):
        rng = random.Random(314159)
        for _ in range(120):
            inputs = {v: rng.choice([-1, 0, 0, 1, 6]) for v in ("a", "b", "c")}

            def grow(depth):
                if not depth or rng.random() < 0.24:
                    value = rng.randint(-80, 80)
                    return str(value), value
                guard = rng.choice(("a", "b", "c"))
                left, yes = grow(depth - 1)
                right, no = grow(depth - 1)
                return f"{guard} ? {left} : {right}", (yes if inputs[guard] else no)

            expression, expected = grow(4)
            source = f"input a; input b; input c; print {expression};"
            for optimized in (False, True):
                vm = c.Machine(c.compile_source(source, optimize=optimized), inputs=inputs)
                self.assertEqual(vm.run().output, (expected,))
            self.assertEqual(c.interpret(source, inputs=inputs).output, (expected,))

    def test_cli_source_and_suite(self):
        def invoke(*args, data=b""):
            process = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *args],
                                     cwd=ROOT, input=data, capture_output=True, timeout=30)
            self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
            return process.stdout
        for mode in ([], ["--optimize"], ["--reference"]):
            self.assertEqual(invoke("run", "examples/shares.chalk", *mode, "--input", "amount=17",
                                    "--input", "parts=0"), b"0\n0\n")
        report = invoke("test", "examples/shares.chalk", "examples/shares.tests.json",
                        "--require-complete", "--json")
        self.assertEqual(json.loads(report)["summary"]["passed"], 6)
        self.assertIn(b"conditional ?:", invoke("tree", "-", data=b"print 1 ? 5 : 0;"))
