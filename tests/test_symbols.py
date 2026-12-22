"""Source positions, symbol identity and no-overwrite CLI behavior."""
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from chalkstep import ChalkError, SourceIndex, compile_source, rename, run
from chalkstep.model import MAX_SOURCE


ROOT = Path(__file__).resolve().parents[1]
SCOPES = (ROOT / "examples/scopes.chalk").read_text(encoding="utf-8")


class SymbolTests(unittest.TestCase):
    def test_lookup_initializer_and_shadow(self):
        index = SourceIndex(SCOPES)
        outer, units, inner = index.symbols
        self.assertEqual([s.slot for s in index.symbols], [0, 1, 2])
        self.assertIs(outer, index.find(4, 17))
        self.assertIs(outer, index.find(4, 21))
        self.assertIs(inner, index.find(4, 9))
        self.assertIs(inner, index.find(5, 11))
        self.assertIs(units, index.find(5, 19))
        self.assertEqual([site.line for site in outer.uses], [4, 7, 8, 9])
        self.assertEqual(inner.uses[0].role, "read")
        self.assertEqual(index.rename(5, 12, "price"), SCOPES)
        self.assertIn("4:17  read", outer.render())
        self.assertNotIn("4:17", outer.render(details=False))
        with self.assertRaises(ChalkError) as error:
            index.rename(4, 9, "units")
        self.assertEqual(error.exception.phase, "rename")
        self.assertEqual(SCOPES[error.exception.span.start:error.exception.span.end], "units")

    def test_function_variable_and_parameter_namespaces(self):
        source = "fn x(x) = x+x;\ninput x;\nx=x(x);\nprint x;"
        index = SourceIndex(source)
        fn, param, inp = index.symbols
        self.assertEqual((fn.kind, param.kind, inp.kind), ("function", "parameter", "input"))
        self.assertEqual([u.role for u in fn.uses], ["call"])
        self.assertEqual([u.role for u in inp.uses], ["write", "read", "read"])
        self.assertEqual(len(param.uses), 2)
        self.assertEqual(index.rename(3, 3, "double"),
                         "fn double(x) = x+x;\ninput x;\nx=double(x);\nprint x;")
        proposed = index.rename(2, 7, "amount")
        self.assertEqual(compile_source(proposed).inputs, ("amount",))
        self.assertEqual(run(proposed, inputs={"amount": 5}).globals, {"amount": 10})
        self.assertEqual(index.rename(1, 6, "fn"),
                         "fn x(fn) = fn+fn;\ninput x;\nx=x(x);\nprint x;")

    def test_skipped_branches_and_assignments_cannot_hide_capture(self):
        for body in ("if 0 { print a; }", "if 0 { a=3; }", "print 1 || a;"):
            source = "let a=1; { let b=2; " + body + " }"
            with self.assertRaisesRegex(ChalkError, "binding"):
                rename(source, 1, 5, "b")
        self.assertEqual(SourceIndex("// just a comment").symbols, ())

    def test_reject_punctuation_and_past_line_positions(self):
        index = SourceIndex(SCOPES)
        for location in ((1, 1), (1, 4), (1, 10), (1, 25), (3, 1), (12, 1)):
            with self.subTest(location=location), self.assertRaises(ChalkError):
                index.find(*location)
        for val in (False, True, 0, -1, 0.5, "5"):
            with self.assertRaises(ValueError):
                index.find(1, val)
        for invalid in ("", "let", "print", "1a", "a+b", "π", "x"*65, "a\n", True):
            with self.assertRaisesRegex(ChalkError, "identifier"):
                index.rename(1, 5, invalid)
        prefix = "let x=1; //"
        source = prefix + "a"*(MAX_SOURCE-len(prefix))
        with self.assertRaisesRegex(ChalkError, "source limit"):
            rename(source, 1, 5, "longer")

    def test_cli_json_position_bytes_and_exclusive_output(self):
        def cli(*args, stdin=b"", status=0):
            proc = subprocess.run([sys.executable, "-B", "-m", "chalkstep", *map(str, args)],
                                  cwd=ROOT, input=stdin, capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, status, proc.stderr)
            self.assertNotIn(b"Traceback", proc.stderr)
            return proc
        path = "examples/scopes.chalk"
        selection = cli("symbols", path, "4:18", "--json")
        expected = asdict(SourceIndex(SCOPES).find(4, 18))
        self.assertEqual(json.loads(selection.stdout)["symbols"], [json.loads(json.dumps(expected))])
        self.assertIn(b"4:9  variable price", cli("symbols", path).stdout)
        cli("symbols", path, "0:3", status=2)
        cli("symbols", path, "3:1", status=1)
        text = "// 🍒 target\r\nlet target=2;\tprint target; // target".encode()
        expected = "// 🍒 target\r\nlet fruit=2;\tprint fruit; // target".encode()
        self.assertEqual(cli("rename", "-", "2:6", "fruit", stdin=text).stdout, expected)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "new lesson.chalk"
            cli("rename", path, "4:9", "units", "-o", out, status=1)
            self.assertFalse(out.exists())
            cli("rename", path, "4:9", "sale_price", "-o", out)
            content = out.read_bytes()
            cli("rename", path, "1:5", "dollars", "-o", out, status=2)
            self.assertEqual(out.read_bytes(), content)
            self.assertEqual(cli("run", out).stdout.splitlines(), [b"18", b"24"])
