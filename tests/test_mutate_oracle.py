"""Compare one-operator mutation reports with independent integer arithmetic."""

from collections import Counter
from fractions import Fraction
import json
import operator as op
import re
import unittest

from chalkstep import interpret


def quotient(a, b):
    return int(Fraction(a, b))


# Ordered exactly as the source expressions generated below.
OPS = {
    "+": ("-", op.add), "-": ("+", op.sub),
    "*": ("/", op.mul), "/": ("*", quotient),
    "%": ("/", lambda a, b: a - b * quotient(a, b)),
    "<=": ("<", op.le), "<": ("<=", op.lt),
    ">=": (">", op.ge), ">": (">=", op.gt),
    "==": ("!=", op.eq), "!=": ("==", op.ne),
    "&&": ("||", lambda a, b: bool(a and b)),
    "||": ("&&", lambda a, b: bool(a or b)),
}
MARKED = (
    "// π + - && are not sites\r\n"
    "fn unused(x) = x @+ 9;\n"
    "fn combine(a,b) = a @+ b;\n"
    "input a; input b;\n"
    "print combine(a,b); print combine(b,a); print -a;\n"
    + "\n".join(f"print a @{symbol} b;" for symbol in OPS if symbol != "+")
)
SOURCE = MARKED.replace("@", "")
PAIRS = (("zero", 0, 3), ("tie", 1, 1), ("signed", -7, 3))


def outputs(a, b, site=None):
    # Site 0 is never called. Site 1 affects *both* inlined copies.
    def apply(index, symbol, x, y):
        if site == index:
            symbol = OPS[symbol][0]
        return int(OPS[symbol][1](x, y))

    values = [apply(1, "+", a, b), apply(1, "+", b, a), -a]
    values.extend(apply(i, s, a, b) for i, s in enumerate(OPS, 1) if s != "+")
    return values


def suite(rows):
    cases = [dict(name=name, inputs=inputs, output=output) for name, inputs, output in rows]
    return json.dumps({"format": "chalkstep-tests/1", "cases": cases})


class MutationOracle(unittest.TestCase):
    def test_expected_outputs_against_independent_source_variants(self):
        # Every binary in this corpus is isolated. Changing its spelling here
        # cannot alter precedence. The mixed-precedence test below is separate.
        for i, token in enumerate(re.finditer(r"@(\S+)", MARKED)):
            start = token.start() - i
            symbol = token.group(1)
            version = SOURCE[:start] + OPS[symbol][0] + SOURCE[start + len(symbol):]
            for _, a, b in PAIRS:
                reference = interpret(version, inputs={"a": a, "b": b})
                self.assertEqual(tuple(outputs(a, b, i)), reference.output)

    def test_all_binary_sites_once_in_source_order(self):
        from chalkstep import mutate

        cases = suite((name, dict(a=a, b=b), outputs(a, b)) for name, a, b in PAIRS)
        report = mutate(SOURCE, cases)
        self.assertEqual("complete", report["status"])
        self.assertIn("baseline", report)
        sites = list(re.finditer(r"@(\S+)", MARKED))
        self.assertEqual(len(sites), len(report["mutants"]))
        statuses = Counter()
        for i, (site, row) in enumerate(zip(sites, report["mutants"])):
            symbol = site.group(1)
            start = site.start() - i
            prefix = SOURCE[:start]
            want = (start, start + len(symbol), prefix.count("\n") + 1,
                    len(prefix.rsplit("\n", 1)[-1]) + 1, symbol, OPS[symbol][0])
            got = tuple(row[k] for k in ("start", "end", "line", "column",
                                         "original", "replacement"))
            self.assertEqual(want, got)
            first = next((name for name, a, b in PAIRS
                          if outputs(a, b, i) != outputs(a, b)), None)
            status = "detected" if first else "survived"
            statuses[status] += 1
            self.assertEqual((status, first), (row["status"], row.get("case")))
            self.assertEqual(0, row["limited"])
            self.assertGreater(row["steps"], 0)
        for status in ("detected", "survived", "inconclusive"):
            self.assertEqual(statuses[status], report["summary"][status])

    def test_one_function_edit_reaches_every_call(self):
        from chalkstep import mutate

        source = "fn f(x) = x + 2; print f(1) == f(1);"
        report = mutate(source, suite([("equal", {}, [1])]))
        # Updating only one inline copy would incorrectly break the equality.
        self.assertEqual([("+", "survived"), ("==", "detected")],
                         [(r["original"], r["status"]) for r in report["mutants"]])

    def test_mutation_preserves_original_grouping(self):
        from chalkstep import mutate

        source = "input x; input y; input z; print x && y && z;"
        text = suite([("left", dict(x=1, y=0, z=0), [0]),
                      ("right", dict(x=0, y=0, z=1), [0])])
        # (x || y) && z survives. Reparsed x || (y && z) fails on "left".
        first, second = mutate(source, text)["mutants"]
        self.assertEqual("survived", first["status"])
        self.assertEqual(("detected", "right"), (second["status"], second["case"]))

    def test_limit_is_not_a_detection(self):
        from chalkstep import mutate

        # n-n reaches zero. n+n may hit the budget first, or overflow immediately.
        source = "input n; while n { n = n - n; } print n;"
        slow = ("slow", {"n": 1}, [0])
        overflow = ("overflow", {"n": 2**62}, [0])
        for cases, status, verdict, detection in (
            ([slow], "inconclusive", "inconclusive", None),
            ([slow, overflow], "complete", "detected", "overflow"),
        ):
            report = mutate(source, suite(cases), limit=50)
            row, = report["mutants"]
            self.assertEqual(status, report["status"])
            self.assertEqual((verdict, detection), (row["status"], row.get("case")))
            self.assertEqual((len(cases), 1), (row["cases"], row["limited"]))
        report = mutate("if 3 < 3 { print 1; } print 0;",
                        suite([("silent", {}, [0])]), output_limit=1)
        self.assertEqual("inconclusive", report["mutants"][0]["status"])

    def test_bad_baseline_blocks_variants(self):
        from chalkstep import mutate

        report = mutate("print 3 + 4;", suite([("wrong", {}, [6])]))
        self.assertEqual("baseline-failed", report["status"])
        self.assertEqual([], report["mutants"])
