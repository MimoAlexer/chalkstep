"""Prompt transactions must agree with exported ordinary source."""
from io import StringIO
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

from chalkstep import ChalkError, Console, Span, interpret, run
from chalkstep.console import MAX_ENTRIES, repl


ROOT = Path(__file__).resolve().parents[1]


class ConsoleTests(unittest.TestCase):
    def test_failures_and_aliases_cannot_change_committed_state(self):
        shell = Console()
        result = shell.submit("let x = 7")
        result.globals["x"] = 99
        shell.variables.clear()
        self.assertEqual(shell.variables, {"x": 7})
        source = shell.source
        for bad in ("x = 6; print 0; assert 0;", "x = 1 / 0", "let x = 8", "let y = missing",
                    "let y = @;", "input y;", "x; print 0;", "missing()"):
            with self.assertRaises(ChalkError):
                shell.submit(bad)
            self.assertEqual(shell.variables, {"x": 7})
            self.assertEqual(shell.source, source)
        self.assertEqual(shell.submit("x").output, (7,))
        self.assertEqual(shell.count, 2)

    def test_error_offsets_refer_only_to_the_user_entry(self):
        shell = Console()
        shell.submit("let n = 5; let x = 0;")
        for raw, bad in (("n / x", "/"), ("x = n % x", "%"), ("unknown + 1", "unknown"),
                         ("print n / x;", "/"), ("n = 2;\nassert x;", "assert")):
            with self.assertRaises(ChalkError) as caught:
                shell.submit(raw)
            self.assertEqual(caught.exception.span, Span(raw.index(bad), raw.index(bad) + len(bad)))

    def test_export_and_undo_equivalence_under_random_edits(self):
        rng = random.Random(458)
        for optimize in (False, True):
            shell = Console(optimize=optimize)
            shell.submit("let x = 5; let y = 0;")
            outputs = [()]
            for _ in range(90):
                if shell.count > 1 and rng.randrange(5) == 0:
                    shell.undo()
                    outputs.pop()
                else:
                    statement = rng.choice([
                        "x = x + 3", "y = y + x", "x % 5", "y - x // inspect",
                        "{ let y = x + 2; print y; }", "if x > 9 { x = x - 2; }",
                    ])
                    outputs.append(shell.submit(statement).output)
                actual = interpret(shell.source)
                self.assertEqual(shell.variables, actual.globals)
                self.assertEqual(tuple(v for row in outputs for v in row), actual.output)
            self.assertEqual(run(shell.source).globals, shell.variables)

    def test_limits_charge_faults_and_undo(self):
        shell = Console(limit=10, total_limit=20)
        shell.submit("let x = 2")
        first = shell.remaining
        self.assertEqual(first, 16)
        with self.assertRaisesRegex(ChalkError, "limit"):
            shell.submit("while x {}")
        self.assertEqual(shell.remaining, 6)
        shell.undo()
        self.assertEqual(shell.remaining, 6)
        self.assertEqual(shell.variables, {})
        shell.submit("1")
        with self.assertRaisesRegex(ChalkError, "limit"):
            shell.submit("1")
        self.assertEqual(shell.remaining, 0)
        self.assertEqual(shell.source, "print 1;\n")
        shell.reset()
        self.assertEqual((shell.count, shell.remaining), (0, 20))
        with self.assertRaises(ValueError):
            shell.undo()

    def test_empty_entries_and_history_limits(self):
        shell = Console()
        for item in ("", "  ", "// hello"):
            self.assertEqual(shell.submit(item).steps, 0)
        self.assertEqual(shell.count, 0)
        for i in range(MAX_ENTRIES):
            shell.submit("{ let x = 1; }")
        with self.assertRaisesRegex(ChalkError, "history"):
            shell.submit("3")
        shell.undo()
        shell.submit("3")
        self.assertEqual(run(shell.source).output, (3,))

    def test_repl_mixed_commands_and_unterminated_block(self):
        stream = StringIO("let input = 6\ninput * (2 +\n 1)\n:vars\n:undo\n:source\n"
                          "input = input + 1\ninput\n:disasm\n:reset\nif 1 {\n")
        out, err = StringIO(), StringIO()
        self.assertEqual(repl(Console(), stream, out, err), 1)
        self.assertEqual(out.getvalue(), "18\n7\n")
        self.assertIn("expected '}'", err.getvalue())
        self.assertIn("HALT", err.getvalue())
        self.assertIn("let input = 6;", err.getvalue())

    def test_multiline_lexical_diagnostic_and_recovery(self):
        out, err = StringIO(), StringIO()
        status = repl(Console(), StringIO("if 1 {\n  print @;\n}\n7\n"), out, err)
        self.assertEqual(status, 1)
        self.assertIn("<console>:2:9: lex:", err.getvalue())
        self.assertEqual(out.getvalue(), "7\n")

    def test_pasted_block_with_lex_error_never_commits_later_lines(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "unexpected.chalk"
            for bad in ("@", "(", ")", "(1+@", "1@ // }", "@ { }"):
                with self.subTest(bad=bad):
                    console = Console()
                    stream = StringIO("let x = 1\nif 0 {\n x = " + bad + ";\n x = 99;\n"
                                      f" :save {path}\n}}\nx\n:source\n")
                    out, err = StringIO(), StringIO()
                    self.assertEqual(repl(console, stream, out, err), 1)
                    self.assertEqual(out.getvalue(), "1\n")
                    self.assertEqual(console.variables, {"x": 1})
                    self.assertNotIn("99", console.source)
                    self.assertFalse(path.exists())

    def test_explicit_cancellation_and_eof_preserve_committed_values(self):
        for ending, status, expected in ((":cancel\nx\n", 0, "7\n"), ("", 1, "")):
            console = Console()
            stream = StringIO("let x=7\nif 1 {\nx=@;\nx=4;\n" + ending)
            out, err = StringIO(), StringIO()
            self.assertEqual(repl(console, stream, out, err), status)
            self.assertEqual(out.getvalue(), expected)
            self.assertEqual(console.variables, {"x": 7})

    def test_optimized_exports_also_fit_the_default_compiler(self):
        console = Console(optimize=True)
        expr = "&&".join(["0"] * 96)
        with self.assertRaisesRegex(ChalkError, "combined program"):
            for _ in range(150):
                console.submit(expr)
        self.assertGreater(console.count, 100)
        self.assertEqual(run(console.source).output, (0,) * console.count)
        console.undo()
        self.assertEqual(console.submit(expr).output, (0,))

    def test_shortcut_uses_the_final_statement_in_a_group(self):
        self.assertEqual(Console().submit("if 1 { print 3; } print 4 // ok").output, (3, 4))

    def test_two_process_source_export(self):
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "my lesson.chalk"
            session = (ROOT / "examples/factorial.repl").read_text(encoding="utf-8")
            commands = session.replace(":quit", f":save {destination}\n:quit")
            proc = subprocess.run([sys.executable, "-m", "chalkstep", "repl", "--optimize"],
                                  cwd=ROOT, input=commands, text=True, capture_output=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "720\n120\n")
            replay = subprocess.run([sys.executable, "-m", "chalkstep", "run", str(destination)],
                                    cwd=ROOT, text=True, input="", capture_output=True, timeout=15)
            self.assertEqual(replay.returncode, 0, replay.stderr)
            self.assertEqual(replay.stdout, proc.stdout)
            data = destination.read_bytes()
            status = repl(Console(), StringIO(f"1\n:save {destination}\n"), StringIO(), StringIO())
            self.assertEqual(status, 1)
            self.assertEqual(destination.read_bytes(), data)
