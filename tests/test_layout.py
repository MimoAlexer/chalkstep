"""Check formatting without trusting the formatter to predict runtime effects."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chalkstep import ChalkError, Span, Token, compile_source, format_source, run, scan, workbook


ROOT = Path(__file__).resolve().parents[1]
ROUGH = (ROOT / "examples/rough.chalk").read_text(encoding="utf-8")
NEAT = """// A square and a running total
fn square(x) = x * x;
let i = 0;
let sum = 0;
while i < 4 {
    i = i + 1;  // count first
    sum = sum + square(i);
}
print sum;  // expect 30
"""


class SourceLayout(unittest.TestCase):
    def test_line_comments_and_unary_operators(self):
        for raw, expected in (
            ("", ""), ("   \t\r\n", ""), ("// line\r\n", "// line\n"),
            ("print 3+ // midway\n2;", "print 3 +  // midway\n    2;\n"),
            ("print   1- - 2;", "print 1 - -2;\n"),
            ("let a=4;if(a){}else{print ! !a;}",
             "let a = 4;\nif (a) {} else {\n    print !!a;\n}\n"),
            ("if 1 {print 2;}// note\nelse{ }", "if 1 {\n    print 2;\n}  // note\nelse {}\n"),
            ("print - 9223372036854775808;", "print -9223372036854775808;\n"),
            ("fn f(x,y)=x/y;print f(4,2);", "fn f(x, y) = x / y;\nprint f(4, 2);\n"),
            (ROUGH, NEAT),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(format_source(raw), expected)
                self.assertEqual(format_source(expected), expected)
                self.assertEqual(run(raw).output, run(expected).output)

    def test_all_example_programs_and_workbook_cases(self):
        examples = [p.read_text(encoding="utf-8") for p in (ROOT / "examples").glob("*.chalk")]
        examples.extend(code for lesson in workbook() for code in (lesson.starter, lesson.solution))
        for source in examples:
            formatted = format_source(source)
            self.assertEqual(format_source(formatted), formatted)
            for flag in (False, True):
                before = compile_source(source, optimize=flag)
                after = compile_source(formatted, optimize=flag)
                self.assertEqual(before.slots, after.slots)
                self.assertEqual([(i.op, i.arg) for i in before.code],
                                 [(i.op, i.arg) for i in after.code])

    def test_token_positions_include_unicode_comments_and_eof(self):
        text = "// π\r\n\tprint 001<=3&& !x;"
        tokens = scan(text)
        self.assertIsInstance(tokens, tuple)
        self.assertIsInstance(tokens[0], Token)
        self.assertEqual(tokens[0].text, "// π\r")
        self.assertEqual(tokens[1].span, Span(7, 12))
        self.assertEqual([t.kind for t in tokens],
                         ["comment", "print", "num", "<=", "num", "&&", "!", "id", ";", "eof"])
        for token in tokens:
            self.assertEqual(text[token.span.start:token.span.end], token.text)
        self.assertEqual(tokens[-1].span, Span(len(text), len(text)))
        self.assertEqual([t.text for t in scan("print (")], ["print", "(", ""])
        with self.assertRaisesRegex(ChalkError, "unexpected character"):
            scan("print @;")

    def test_invalid_or_too_large_result_is_rejected(self):
        for source in ("print missing;", "print 1", "break;", "let a=1;let a=2;"):
            with self.assertRaises(ChalkError):
                format_source(source)
        large = "{" * 80 + "print 1;" * 300 + "}" * 80
        compile_source(large)
        with self.assertRaisesRegex(ChalkError, "formatted program exceeds"):
            format_source(large)

    def test_cli_workflow_and_tokens_before_parsing(self):
        def cli(*args, stdin="", status=0):
            p = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *map(str, args)],
                               cwd=ROOT, input=stdin.encode("utf-8"), capture_output=True, timeout=15)
            self.assertEqual(p.returncode, status, p.stderr)
            self.assertNotIn(b"Traceback", p.stderr)
            return p
        example = "examples/rough.chalk"
        self.assertEqual(cli("format", example).stdout, NEAT.encode("utf-8"))
        self.assertIn(b"would format", cli("format", example, "--check", status=3).stdout)
        self.assertIn(b"formatted", cli("format", "-", "--check", stdin=NEAT).stdout)
        self.assertEqual(cli("format", "-", stdin="print ;", status=1).stdout, b"")
        partial = cli("tokens", "-", "--json", stdin="// α\nprint (")
        rows = json.loads(partial.stdout)["tokens"]
        self.assertEqual(rows[-1]["kind"], "eof")
        self.assertEqual((rows[1]["line"], rows[1]["column"]), (2, 1))
        self.assertEqual(rows[0]["text"], "// α")
        shown = cli("tokens", "-", stdin="// \x1b[1;1H\nprint 9;").stdout
        self.assertNotIn(b"\x1b", shown)
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "formatted code.chalk"
            cli("format", "-", "-o", dest, stdin="bad", status=1)
            self.assertFalse(dest.exists())
            cli("format", example, "-o", dest)
            cli("format", "-", "-o", dest, stdin="print 0;", status=2)
            self.assertEqual(dest.read_bytes(), NEAT.encode("utf-8"))
            self.assertEqual(cli("run", dest).stdout.splitlines(), [b"30"])
