"""Syntax limits and diagnostics must fail in-language."""
import unittest

from chalkstep import ChalkError, Span, compile_source, interpret, run
from chalkstep.model import MAX_DEPTH, MAX_SOURCE


class FrontendTests(unittest.TestCase):
    def reject(self, source, phase):
        for fn in (compile_source, interpret):
            with self.subTest(source=source[:60], fn=fn.__name__):
                with self.assertRaises(ChalkError) as error:
                    fn(source)
                self.assertEqual(error.exception.phase, phase)
                self.assertLessEqual(error.exception.span.end, len(source))

    def test_lexical_errors_and_unsupported_host_syntax(self):
        for text in ('print "text";', "let ä = 2;", "print １;", "print x.y;",
                     "print x[0];", "print 1 | 2;", "//\ud800\n", "let " + "x"*65 + " = 1;"):
            self.reject(text, "lex")
        for text in ("abc();", "let if = 1;", "print 1(2);", "import sys;",
                     "let x = ;", "if 1 {", "while {}", "print 4 +", "print ();", "else {}"):
            self.reject(text, "parse")

    def test_limits_are_structured_errors(self):
        self.reject(" " * (MAX_SOURCE + 1), "limit")
        self.reject("print " + "-" * 4000 + "1;", "limit")
        self.reject("print " + "(" * 4000 + "1" + ")" * 4000 + ";", "limit")
        self.reject("print " + "1+" * 10000 + "1;", "limit")
        self.reject("{" * 2000 + "}" * 2000, "limit")
        self.reject("".join(f"let a{i} = {i};" for i in range(257)), "limit")
        self.reject("print " + "1" * 6000 + ";", "parse")
        self.reject("print 9223372036854775808;", "parse")
        self.reject("print -9223372036854775809;", "parse")
        self.assertEqual(run("print " + "0" * 6000 + "8;").output, (8,))
        self.assertEqual(run(" " * MAX_SOURCE).output, ())
        nested = "{" * MAX_DEPTH + "print " + "-" * MAX_DEPTH + "1;" + "}" * MAX_DEPTH
        self.assertEqual(run(nested).output, interpret(nested).output)

    def test_eof_spans(self):
        for text in ("let x =", "print 23", "if 1 {", "print (1"):
            with self.assertRaises(ChalkError) as caught:
                compile_source(text)
            self.assertEqual(caught.exception.span, Span(len(text), len(text)))
            self.assertTrue(caught.exception.render(text).endswith("^"))

    def test_shadow_initializer_and_dead_branch_analysis(self):
        self.assertEqual(run("let a = 2; { let a = a * 2; print a; } print a;").output,
                         (4, 2))
        self.reject("if 0 { let x = 2; } else { print x; }", "resolve")
        self.reject("while 0 { missing = 1; }", "resolve")
        self.reject("print 1 || missing;", "resolve")
