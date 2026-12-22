"""Each visited scope consumes work, even with no executable statements."""
import unittest

from chalkstep import ChalkError, Span, crosscheck, interpret, run


class BlockBudgetTests(unittest.TestCase):
    def test_nested_and_empty_blocks_count_once_per_entry(self):
        self.assertEqual(interpret("").steps, 0)
        self.assertEqual(interpret("{}").steps, 1)
        self.assertEqual(interpret("{ {} {{} {}} }").steps, 5)
        self.assertEqual(interpret("if 0 {{{}}} else {}").steps, 3)
        self.assertEqual(interpret("while 0 {{{}}}").steps, 2)
        self.assertEqual(interpret("while 1 { {} break; }").steps, 5)
        self.assertEqual(interpret("if 1 {{print 3;}} else {{{}}}").steps, 6)
        self.assertEqual(interpret("print 1 ? 2 : 3 / 0;").steps, 4)

    def test_precise_limit_at_empty_child_in_first_iteration(self):
        source = "while 1 {" + "{}" * 3000 + "}"
        # Control and literal, loop body, then 21 successful empty children.
        with self.assertRaises(ChalkError) as caught:
            interpret(source, limit=24)
        offset = source.index("{}") + 21 * 2
        self.assertEqual(caught.exception.span, Span(offset, offset + 2))
        self.assertEqual(caught.exception.phase, "limit")
        report = crosscheck(source, {}, limit=24)
        self.assertEqual((report["engine"], report["work"]["total"]), ("reference", 24))

    def test_each_reentry_and_exact_boundary(self):
        source = "let i=2; while i { {} i=i-1; } print i;"
        # let and literal, two times eight, final guard pair, print and load.
        self.assertEqual(interpret(source, limit=22).steps, 22)
        self.assertEqual(interpret(source).output, run(source).output)
        with self.assertRaises(ChalkError):
            interpret(source, limit=21)
