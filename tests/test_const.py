"""Exercise source tools and the independent lifetime of each const binding."""
from io import StringIO
from pathlib import Path
import unittest

import chalkstep as c
from chalkstep.console import repl


EXAMPLE = (Path(__file__).resolve().parents[1] / "examples/receipts.chalk").read_text(encoding="utf-8")


class Constants(unittest.TestCase):
    def test_receipts(self):
        for n in range(12):
            expected = tuple(range(7, 7*(n+1), 7)) + (7*n*(n+1)//2,)
            args = dict(units=n, price=7)
            self.assertEqual(c.interpret(EXAMPLE, inputs=args).output, expected)
            for optimize in (False, True):
                program = c.compile_source(EXAMPLE, optimize=optimize)
                for copy in (program, c.loads(c.dumps(program)), c.unpack(c.pack(program))):
                    result = c.Machine(copy, inputs=args).run()
                    self.assertEqual(result.output, expected)
                    self.assertEqual(result.globals, dict(args, unitPrice=7, row=n+1, total=expected[-1]))

    def test_contextual_keyword_and_scoped_rename(self):
        raw = "const x=6;{let x=x+1;x=x*2;print x;}print x;"
        expected = "const const=6;{let x=const+1;x=x*2;print x;}print const;"
        self.assertEqual(c.rename(raw, 1, 7, "const"), expected)
        self.assertEqual(c.run(c.format_source(expected)).output, (14, 6))
        self.assertEqual(c.format_source("const const=1;print const;"), "const const = 1;\nprint const;\n")
        self.assertEqual([s.kind for s in c.SourceIndex(raw).symbols], ["constant", "variable"])
        self.assertEqual([w.code for w in c.lint(raw)], ["shadowed-name"])
        view = c.SyntaxTree(raw)
        top, = (n for n in view.nodes if n.kind == "const")
        self.assertEqual((top.slot, top.value), (0, "x"))
        self.assertEqual([n.declaration for n in view.nodes if n.kind == "read" and n.slot == 0],
                         [top.id, top.id])

    def test_initializer_and_reassignment_failures_are_distinct(self):
        for src in ("const r=r+1;", "let r=1; const r=2;", "const r=1; let r=2;"):
            with self.assertRaises(c.ChalkError) as cm:
                c.compile_source(src)
            self.assertEqual(cm.exception.phase, "resolve")
        src = "const k=1; if 0 { k=unknown; }"
        with self.assertRaises(c.ChalkError) as cm:
            c.compile_source(src, optimize=True)
        self.assertEqual(cm.exception.message, "cannot assign to constant 'k'")
        bad = "const bad=1/0; print 1;"
        for mode in (False, True):
            with self.assertRaises(c.ChalkError) as cm:
                c.Machine(c.compile_source(bad, optimize=mode)).run()
            self.assertEqual(cm.exception.span.start, bad.index("/"))

    def test_literal_propagation_keeps_the_definition(self):
        src = "const r=7; const area=r*r; print area + 1;"
        pair = c.compare_optimization(src)
        self.assertTrue(any(i.op == "LOAD" for i in pair.original.code))
        self.assertFalse(any(i.op == "LOAD" for i in pair.optimized.code))
        self.assertEqual(c.Machine(pair.optimized).run().globals, {"r": 7, "area": 49})

    def test_console_definitions_shadowing_reset_and_export(self):
        shell = c.Console(optimize=True)
        shell.submit("fn const(x) = x + 1")
        shell.submit("let const = 7")
        shell.submit("const rate = const(const); { const local=rate; }")
        self.assertEqual(shell.submit("const(2)").output, (3,))
        self.assertEqual(shell.submit("{let rate=rate; rate=10; print rate;}").output, (10,))
        self.assertEqual(shell.constants, frozenset({"rate"}))
        self.assertEqual(shell.submit("rate").output, (8,))
        self.assertEqual(c.interpret(shell.source).output, (3, 10, 8))
        shell.reset()
        self.assertFalse(shell.constants)
        stdout, stderr = StringIO(), StringIO()
        status = repl(shell, StringIO("const rate=9\n:vars\nrate=0\nrate\n:quit\n"), stdout, stderr)
        self.assertEqual((status, stdout.getvalue()), (1, "9\n"))
        self.assertIn("read-only  rate", stderr.getvalue())
        self.assertIn("cannot assign to constant", stderr.getvalue())
