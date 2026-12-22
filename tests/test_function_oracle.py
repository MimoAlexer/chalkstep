"""Public-API oracles for pure expression functions and strict calls."""

from fractions import Fraction
from itertools import product
import unittest

from chalkstep import ChalkError, Machine, compile_source, dumps, interpret, loads, run


NESTED = """
fn one() = 1;
input shift;
fn shift(shift) = shift * 2 + one();
input y;
fn gap(shift, y) = shift(y) - shift(shift) + 4;
fn blend(shift, y) = 3 * gap(y, shift) + gap(shift, y);
print shift(shift(shift));
print gap(shift, y);
print blend(shift, y);
{ let shift = shift + y; print gap(shift, y); }
"""

SIGNED = """
fn divide(a, b) = a / b;
fn remainder(a, b) = a % b;
fn guarded(a) = a && divide(7, a);
fn fault() = 1 / 0;
input a;
input b;
print divide(a, b);
print remainder(a, b);
print remainder(-9223372036854775808, -1);
print guarded(a);
print 0 && fault();
print 4 || fault();
"""

# Brackets mark the first fault, either at the call site or in a body.
FAULTS = (
    "fn first(x, y) = x; print first(7, 3 [/] 0);",
    "fn second(x, y) = y; print second(1 [%] 0, 5 / 0);",
    "fn fail(a, b) = 1 / 0; print fail(9223372036854775807 [+] 1, 2 % 0);",
    "fn twice(x) = x [+] x; print twice(9223372036854775807);",
    "fn inv(x) = [-]x; print inv(-9223372036854775808);",
    "fn div(x, y) = x [/] y; fn next(x) = div(x, -1); print next(-9223372036854775808);",
    "fn bad() = 2 [%] 0; print 0 || bad();",
)


def engines(source, inputs):
    # Compile and deserialize eagerly so compile-time failures cannot be
    # mistaken for the runtime faults that strict calls must preserve.
    program = loads(dumps(compile_source(source, optimize=True)))
    return (
        lambda: run(source, inputs=inputs),
        lambda: interpret(source, inputs=inputs),
        Machine(program, inputs=inputs).run,
    )


class FunctionOracle(unittest.TestCase):
    def check_output(self, source, inputs, expected):
        for execute in engines(source, inputs):
            result = execute()
            self.assertEqual(expected, result.output)
            self.assertEqual(inputs, result.globals)

    def test_separate_namespaces_and_argument_isolation(self):
        for x, y in product((-19, -1, 0, 7, 1_000_000), (-5, 0, 11, 2**30)):
            with self.subTest(x=x, y=y):
                # Closed forms eliminate all calls, including nested bindings.
                expected = (4*x + 3, 2*(y-x) + 4, 4*(x-y) + 16, 4 - 2*x)
                self.check_output(NESTED, {"shift": x, "y": y}, expected)

    def test_signed_calls_and_lazy_operators(self):
        cases = ((0, 1), (7, -3), (-7, 3), (-9, -4), (-(2**63), 1), (2**63-1, 3))
        for a, b in cases:
            with self.subTest(a=a, b=b):
                q = int(Fraction(a, b))
                expected = (q, a - b*q, 0, int(0 < abs(a) <= 7), 0, 1)
                self.check_output(SIGNED, {"a": a, "b": b}, expected)

    def test_arguments_run_once_and_in_order(self):
        source = "fn f(x, y) = x + x; input n; print f(n / 2, n % 3);"
        machine = Machine(compile_source(source), inputs={"n": 17})
        sites = [e.start for e in machine.trace() if e.op in ("DIV", "MOD", "ADD")]
        # x is read twice and y is ignored. Both arguments must run once.
        self.assertEqual([source.index(op) for op in "/%+"], sites)
        self.assertEqual((16,), machine.output)

    def test_precise_fault_order(self):
        for marked in FAULTS:
            with self.subTest(marked=marked):
                start = marked.index("[")
                source = marked.replace("[", "").replace("]", "")
                for execute in engines(source, {}):
                    with self.assertRaises(ChalkError) as caught:
                        execute()
                    error = caught.exception
                    self.assertEqual("runtime", error.phase)
                    self.assertEqual((start, start+1), (error.span.start, error.span.end))

    def test_reject_recursion_forward_calls_and_capture(self):
        for source in (
            "fn bad(x) = bad(x); print bad(1);",
            "fn bad() = 0 && bad(); print 1;",
            "fn f() = g(); fn g() = 4; print f();",
            "input x; fn capture() = x; print capture();",
        ):
            for optimize in (False, True):
                with self.subTest(source=source, optimize=optimize):
                    with self.assertRaises(ChalkError):
                        compile_source(source, optimize=optimize)
