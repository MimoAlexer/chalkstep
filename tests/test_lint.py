"""Source warnings are deterministic, conservative and optional."""
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys
import unittest

from chalkstep import ChalkError, Diagnostic, SourceMap, Span, lint, run, workbook


ROOT = Path(__file__).resolve().parents[1]


def codes(source):
    return [w.code for w in lint(source)]


class Feedback(unittest.TestCase):
    def test_counter_example_and_repair(self):
        bad = (ROOT / "examples/stalled.chalk").read_text(encoding="utf-8")
        good = (ROOT / "examples/count.chalk").read_text(encoding="utf-8")
        issues = lint(bad)
        loop, shadow = issues
        self.assertTrue(all(isinstance(w, Diagnostic) for w in issues))
        self.assertEqual((loop.code, loop.line, loop.column), ("invariant-loop", 5, 1))
        self.assertEqual((shadow.code, shadow.line, shadow.column), ("shadowed-name", 6, 9))
        self.assertIn("3:5", shadow.message)
        self.assertEqual(lint(good), ())
        with self.assertRaisesRegex(ChalkError, "limit"):
            run(bad, limit=100, inputs={"limit": 4})
        self.assertEqual(run(good, inputs={"limit": 4}).output, (10,))
        self.assertEqual(run(bad, inputs={"limit": 0}).output, (0,))

    def test_can_leave_outer_loop_or_update_guard(self):
        cases = [
            "input a; while a { if a==3 {break;} }",
            "input a; while a { {a=a-1;} }",
            "input a; while a { while 1 {a=a-1; break;} }",
            "input a; while 1 { if a {continue;} else {break;} }",
            "input a; while a { if a { a=a-1; continue; } }",
        ]
        for source in cases:
            with self.subTest(source=source):
                self.assertNotIn("invariant-loop", codes(source))
        # An inner break does not terminate the outer loop.
        self.assertEqual(codes("while 1 { while 1 {break;} }"), ["invariant-loop"])
        self.assertEqual(codes("while 0 {}"), ["constant-guard"])
        self.assertEqual(codes("while 0 || 8 { continue; }"), ["invariant-loop"])

    def test_only_definite_local_folds(self):
        self.assertEqual(codes("if 3-3 {} else {}"), ["constant-guard"])
        self.assertEqual(codes("assert !(2-1);"), ["false-assertion"])
        self.assertEqual(codes("print 3%(4-4);"), ["zero-divisor"])
        self.assertEqual(codes("print 0 && 5/0; print 1 || 7%0;"), [])
        self.assertEqual(codes("input n; print n && 3/(1-1);"), ["zero-divisor"])
        self.assertEqual(codes("input n; assert n; if n > 1 { print 4/n; }"), [])
        self.assertEqual(codes("print 9223372036854775807+1;"), [])

    def test_shadow_after_initialize_and_binding_lifetime(self):
        source = "let x=9; { let x=x+1; {let x=x+1; print x;} print x; } print x;"
        diagnostics = lint(source)
        self.assertEqual([d.code for d in diagnostics], ["shadowed-name"] * 2)
        self.assertIn("1:5", diagnostics[0].message)
        self.assertIn(f"1:{diagnostics[0].column}", diagnostics[1].message)
        self.assertEqual(codes("{let x=1; print x;} {let x=2; print x;}"), [])
        self.assertEqual(codes("input x; x=7;"), ["unused-value"])
        self.assertEqual(codes("let x=1; x=7;"), ["unused-value"])

    def test_precise_offsets_and_printable_diagnostics(self):
        text = "// ☕\n{\tlet unused=1; // \x1b[32m\n}"
        item, = lint(text)
        start = text.index("unused")
        self.assertEqual(item.span, Span(start, start + 6))
        self.assertEqual((item.line, item.column), (2, 7))
        shown = item.render(text, "a.chalk")
        self.assertEqual(shown, item.render(SourceMap(text), "a.chalk"))
        self.assertNotIn("\x1b", shown)
        self.assertIn("^^^^^^", shown)
        self.assertIn("Hint", shown)
        with self.assertRaisesRegex(ChalkError, "unknown name"):
            lint("if 0 { print missing; }")

    def test_all_worked_solutions_have_no_warnings(self):
        for item in workbook():
            with self.subTest(exercise=item.id):
                self.assertEqual(lint(item.solution), ())

    def test_cli_threshold_machine_output_and_frontend_error(self):
        def call(text, *opts, status=0):
            cmd = [sys.executable, "-B", "-m", "chalkstep", "lint", "-", *opts]
            result = subprocess.run(cmd, cwd=ROOT, input=text, capture_output=True,
                                    text=True, timeout=10)
            self.assertEqual(result.returncode, status, result.stderr)
            self.assertEqual(result.stderr, "")
            return result.stdout

        source = "let x=0;\nx=1;\nassert 0;"
        self.assertIn("2 warnings", call(source))
        self.assertIn("0 warnings", call("let x=2;", "--strict"))
        diagnostics = json.loads(call(source, "--json", "--strict", status=3))
        self.assertEqual(diagnostics, {"count": 2, "diagnostics": [asdict(d) for d in lint(source)]})
        failure = json.loads(call("print @;", "--json", "--strict", status=1))
        self.assertEqual(failure["error"]["phase"], "lex")
