"""Black-box expectations for the weakest-binding, lazy conditional operator."""

from fractions import Fraction
from itertools import product
import operator as op
import unittest

import chalkstep as c


LOW, HIGH = -(2**63), 2**63 - 1
NESTED = """
fn select(a, b, c) = a ? b ? -9223372036854775808 : 29 : c ? -37 : 9223372036854775807;
fn pick(test, x, y) = test ? x : y;
input a; input b; input c;
print select(a, b, c);
print a ? b : c ? 2 : 3;
print (a ? b : c) ? 37 : -37;
print pick(a ? b : c, c ? a : b, b ? c : a);
print 2 * (a ? -9 : 11) + 4;
print !a ? b : c;
"""
LOOP = """
input n;
let sign = n ? 1 : -1;
let i = 0;
let total = 0;
while i < n ? 7 : 0 {
    i = i ? i + 1 : 1;
    if i % 2 ? -3 : 0 { total = total + i; } else { total = total - i; }
}
assert n ? i == n : !i;
print sign;
print total;
"""
OPS = {
    "+": op.add, "-": op.sub, "*": op.mul, "/": lambda a, b: int(Fraction(a, b)),
    "%": lambda a, b: a - b * int(Fraction(a, b)),
    "<": op.lt, "<=": op.le, ">": op.gt, ">=": op.ge, "==": op.eq, "!=": op.ne,
    "&&": lambda a, b: bool(a and b), "||": lambda a, b: bool(a or b),
}
FAULTS = (
    "7 [/] 0", "5 [%] 0", "9223372036854775807 [+] 1",
    "-9223372036854775808 [-] 1", "9223372036854775807 [*] 2",
    "[-](-9223372036854775808)", "-9223372036854775808 [/] -1",
)


def unmark(source):
    return source.replace("[", "").replace("]", "")


class ConditionalOracle(unittest.TestCase):
    def compare(self, marked, args, output=None, *, bindings=None, phase="runtime"):
        source = unmark(marked)
        for mode in ("reference", "ordinary", "optimized"):
            with self.subTest(source=source, inputs=args, engine=mode):
                try:
                    if mode == "reference":
                        result = c.interpret(source, inputs=args, limit=3000)
                    else:
                        program = c.compile_source(source, optimize=mode == "optimized")
                        result = c.Machine(program, inputs=args, limit=3000).run()
                except c.ChalkError as error:
                    if output is not None:
                        raise
                    start, end = marked.index("["), marked.index("]") - 1
                    self.assertEqual((phase, start, end),
                                     (error.phase, error.span.start, error.span.end))
                else:
                    self.assertIsNotNone(output, "Expected an error at the marked token")
                    self.assertEqual(output, result.output)
                    self.assertEqual(args if bindings is None else bindings, result.globals)
                    self.assertTrue(all(type(v) is int for v in result.output))

    def test_nested_arms_and_call_arguments(self):
        for a, b, d in product((LOW, 0, HIGH), repeat=3):
            chosen = b if a else d
            left, right = (a if d else b), (d if b else a)
            expected = (
                (LOW if b else 29) if a else (-37 if d else HIGH),
                b if a else (2 if d else 3),
                37 if chosen else -37,
                left if chosen else right,
                -14 if a else 26,
                d if a else b,
            )
            self.compare(NESTED, dict(a=a, b=b, c=d), expected)

    def test_binary_operators_bind_tighter_in_all_three_positions(self):
        for symbol, calculate in OPS.items():
            source = f"""input a; input b;
                print a {symbol} b ? 71 : -13;
                print a ? a {symbol} b : -19;
                print a ? -19 : a {symbol} b;
            """
            for a, b in ((-7, 3), (0, 2), (6, -3), (2, 2)):
                value = int(calculate(a, b))
                expected = (71 if value else -13, value if a else -19, -19 if a else value)
                self.compare(source, dict(a=a, b=b), expected)

    def test_statement_contexts(self):
        for n in (0, 1, 2, 3, 6, 9):
            sign = 1 if n else -1
            total = (n+1)//2 if n % 2 else -(n//2)
            final = dict(n=n, sign=sign, i=n, total=total)
            self.compare(LOOP, {"n": n}, (sign, total), bindings=final)

    def test_only_the_selected_arm_runs(self):
        for fault in FAULTS:
            for choice, trigger in ((f"x ? {fault} : 43", -1), (f"x ? 43 : {fault}", 0)):
                source = f"// π\nfn f(x) = {choice}; input gate; print f(gate);"
                self.compare(source, {"gate": trigger}, None)
                self.compare(source, {"gate": int(trigger == 0)}, (43,))
            source = f"print 0 ? {fault} : 17; print -1 ? -19 : {fault};"
            self.compare(source, {}, (17, -19))

    def test_fault_order_and_static_checks(self):
        self.compare("print 1 [/] 0 ? 2 % 0 : 3 / 0;", {})
        self.compare("fn first(x,y)=x; print first(1?7:2/0,0?8:3[%]0);", {})
        self.compare("print 0 && 1/0 ? 2 : 4; print 1 || 1/0 ? -3 : 6;", {}, (4, -3))
        for source in (
            "print 1 ? 7 : [missing];",
            "print 0 ? [absent](4) : 7;",
            "fn f(a)=a; print 1 ? 8 : [f]();",
            "input outside; fn f(x)=x ? 1 : [outside]; print f(1);",
        ):
            self.compare(source, {}, phase="resolve")
