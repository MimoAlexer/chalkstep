"""One-edit hints must be small, unambiguous and independently compilable."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

import chalkstep as c
from chalkstep.__main__ import main


TYPO = Path(__file__).resolve().parents[1] / "examples/typo.txt"


def cli(*args):
    stdout, stderr = StringIO(), StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        status = main(["check", str(TYPO), *args])
    return status, stdout.getvalue(), stderr.getvalue()


class Edits(unittest.TestCase):
    def test_check_command_and_location(self):
        before = TYPO.read_bytes()
        status, output, error = cli("--suggest")
        self.assertEqual((status, output), (1, ""))
        self.assertIn("unknown name 'toatl'", error)
        self.assertIn("suggestion at 3:7  replace 'toatl' with 'total'", error)
        self.assertNotIn("suggestion", cli()[2])
        base = json.loads(cli("--json")[1])
        self.assertNotIn("suggestion", base)
        status, output, error = cli("--json", "--suggest", "--optimize")
        self.assertEqual((status, error), (1, ""))
        report = json.loads(output)
        edit = c.suggest(before.decode())
        self.assertIsInstance(edit, c.Suggestion)
        self.assertEqual(report.pop("suggestion"), edit.report())
        self.assertEqual(base, report)
        self.assertEqual(c.run(edit.apply(before.decode())).output, (42,))
        self.assertEqual(cli("--asm", "--suggest")[0], 2)
        self.assertEqual(before, TYPO.read_bytes())

    def test_delimiters_and_operators(self):
        cases = (
            ("print (1 + 2;", "print (1 + 2);"),
            ("if 1 { print 2; // tail\n", "if 1 { print 2;} // tail\n"),
            ("print 1 ? 7 8;", "print 1 ? 7: 8;"),
            ("let n == 0;", "let n = 0;"),
            ("print 1 = 2;", "print 1 == 2;"),
            ("if 5 = 6 {}", "if 5 == 6 {}"),
            ("print 1 & 0;", "print 1 && 0;"),
            ("print 0 | 4;", "print 0 || 4;"),
            ("print 1 // note\nprint 2;", "print 1; // note\nprint 2;"),
        )
        for bad, good in cases:
            for optimized in (False, True):
                with self.subTest(bad=bad, optimized=optimized):
                    hint = c.suggest(bad, optimize=optimized)
                    self.assertEqual(hint.apply(bad), good)
                    self.assertEqual(hint.original, bad[hint.span.start:hint.span.end])
                    self.assertEqual(hint.report()["end"], hint.span.end)
                    c.compile_source(good, optimize=optimized)

    def test_wrong_source_including_stale_insertions(self):
        raw = "// 🌱\r\n\tlet n=7  // keep\nprint n;"
        edit = c.suggest(raw)
        self.assertEqual((edit.line, edit.column), (2, 9))
        self.assertEqual((edit.original, edit.replacement), ("", ";"))
        self.assertEqual(edit.span, c.Span(raw.index("7")+1, raw.index("7")+1))
        self.assertEqual(c.run(edit.apply(raw)).output, (7,))
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            edit.apply(raw + "\n")
        with self.assertRaises(TypeError):
            edit.apply(1)
        with self.assertRaises(TypeError):
            c.suggest(raw, optimize=1)

    def test_no_guess(self):
        for src in ("", "print 0;", "let x = 0; x = 1;", "print no;", "print 2 ** 3;",
                    "let i=1;let j=2;print k;", "if 0 { let b=1;} print a;",
                    "let r=0; print z; print q;", "let x = 1; print @;",
                    "const a=1; b=2;", "fn add(x)=x; print ad(1,2);",
                    "let available=1; print other;", "print 4|;", "if 1 { print 0", " "*65537):
            with self.subTest(source=src[:48]):
                self.assertIsNone(c.suggest(src))

    def test_skipped_branch_parameter_and_statically_valid_fault(self):
        sources = (
            ("const subtotal=2; if 0 { print subtoatl; }", "subtotal"),
            ("fn square(n)=n*n; print sqaure(2);", "square"),
            ("let a=1; { let a=2; print b; }", "a"),
            ("fn scale(rate)=raet / 0; print scale(2);", "rate"),
            ("let total=0; while 1 { toatl=0; }", "total"),
        )
        for bad, expected in sources:
            hint = c.suggest(bad)
            self.assertEqual(hint.replacement, expected)
            c.compile_source(hint.apply(bad))
