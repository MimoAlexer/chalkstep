"""Black-box language tests. Expectations come from math, never from either engine."""

from fractions import Fraction
from math import gcd
import operator as op
import random
import unittest

from chalkstep import ChalkError, interpret, run


def quotient(a, b):
    # int(Fraction) truncates exactly, even where a float would lose bits.
    return int(Fraction(a, b))


# Lowest binding strength first. Ties associate to the left.
LEVELS = (
    {"||": lambda a, b: int(bool(a or b))},
    {"&&": lambda a, b: int(bool(a and b))},
    {"==": op.eq, "!=": op.ne},
    {"<": op.lt, "<=": op.le, ">": op.gt, ">=": op.ge},
    {"+": op.add, "-": op.sub},
    {"*": op.mul, "/": quotient, "%": lambda a, b: a - b * quotient(a, b)},
)
BINARY = {
    symbol: (precedence, function)
    for precedence, level in enumerate(LEVELS)
    for symbol, function in level.items()
}


class SemanticOracle(unittest.TestCase):
    def expect(self, source, output=(), bindings=None):
        """Check both implementations against a third, external expectation."""
        for engine in (run, interpret):
            with self.subTest(engine=engine.__name__, source=source):
                result = engine(source)
                self.assertEqual(output, result.output)
                self.assertEqual(bindings or {}, result.globals)
                for value in (*result.output, *result.globals.values()):
                    self.assertIs(type(value), int)  # True == 1 is insufficient.

    def test_every_binary_precedence_pair(self):
        # Neither potential grouping can divide by zero with these operands.
        for first, (p, f) in BINARY.items():
            for second, (q, g) in BINARY.items():
                for a, b, c in ((-7, 3, 2), (6, -3, 2), (0, 4, -2)):
                    expression = f"{a} {first} {b} {second} {c}"
                    if p >= q:
                        value = g(int(f(a, b)), c)
                    else:
                        value = f(a, int(g(b, c)))
                    self.expect(f"print {expression};", (int(value),))

    def test_exact_wide_signed_division(self):
        rng = random.Random(9157)
        limit = 2**63 - 1
        magnitudes = [(limit, 1), (limit, 3), (2**62 + 1, 7), (5, limit), (1, 3)]
        magnitudes.extend(
            (rng.randrange(1, limit), rng.randrange(1, 100_000)) for _ in range(12)
        )
        for a, b in magnitudes:
            for x, y in ((a, b), (a, -b), (-a, b), (-a, -b)):
                q = quotient(x, y)
                self.expect(f"print {x} / {y}; print {x} % {y};", (q, x - y * q))

    def test_integer_boundaries(self):
        self.expect(
            """
            let low = -9223372036854775808;
            let high = 9223372036854775807;
            print low % -1;
            print low / 1;
            print low % 3;
            print high + low;
            print low / high;
            print high - 1;
            """,
            (0, -(2**63), -2, -1, -1, 2**63 - 2),
            {"low": -(2**63), "high": 2**63 - 1},
        )

    def test_unary_and_short_circuit(self):
        self.expect(
            """
            print !-3;
            print -!0;
            print !!-1;
            print -(-3 + 4) * 2;
            print 0 && 1 / 0;
            print 2 || 1 % 0;
            print 0 || -9 && 4;
            print 3 && (0 || -2);
            if 0 { assert 0; } else { print 5; }
            while 0 { print 1 / 0; }
            """,
            (0, -1, 1, -2, 0, 1, 1, 1, 5),
        )

    def test_divisors_with_block_scope(self):
        # The program emits paired factors n/j in increasing j order. The
        # oracle instead filters the descending range directly.
        for n in (0, 1, 2, 4, 17, 24, 36, 49, 97, 120):
            factors = tuple(d for d in range(n, 0, -1) if n % d == 0)
            total = sum(factors)
            source = f"let n = {n};" + """
                let total = 0;
                let j = 0;
                while j < n {
                    j = j + 1;
                    let remainder = n % j;
                    if remainder == 0 {
                        let n = n / j;
                        total = total + n;
                        print n;
                    } else {
                        let j = j + 1;
                        assert j > 1;
                    }
                }
                assert !n || total >= n;
                print total;
            """
            self.expect(source, (*factors, total), {"n": n, "total": total, "j": n})

    def test_euclid_against_integer_gcd(self):
        rng = random.Random(1187)
        pairs = [(0, 0), (0, 1), (1, 0), (14, 14)]
        pairs.extend((rng.getrandbits(62), rng.getrandbits(62)) for _ in range(28))
        for a, b in pairs:
            answer = gcd(a, b)
            source = f"let x = {a}; let y = {b};" + """
                if x < y {
                    let tmp = x;
                    x = y;
                    y = tmp;
                }
                while y {
                    let tmp = x % y;
                    x = y;
                    y = tmp;
                }
                print x;
            """
            self.expect(source, (answer,), {"x": answer, "y": 0})

    def test_nested_loops_and_shadowing(self):
        # Both the loop-local counter and inner binding must reset on re-entry.
        self.expect(
            """
            let x = 4;
            let row = 0;
            while row < 4 {
                let col = 0;
                while col <= row {
                    let x = x + row;
                    { let x = x + col; print x; }
                    assert x == 4 + row;
                    col = col + 1;
                }
                row = row + 1;
            }
            print x;
            """,
            (4, 5, 6, 6, 7, 8, 7, 8, 9, 10, 4),
            {"x": 4, "row": 4},
        )

    def test_rejections(self):
        cases = (
            ("lex", "print @;", "@"),
            # Call syntax is valid. A variable never supplies a function.
            ("resolve", "let f = 1; print f(0);", "f"),
            ("resolve", "if 0 { print missing; }", "missing"),
            ("resolve", "print 0 && absent;", "absent"),
            ("resolve", "let duplicate = 1; let duplicate = 2;", "duplicate"),
            ("resolve", "{ let local = 1; } print local;", "local"),
            ("resolve", "let recursive = recursive;", "recursive"),
            ("runtime", "// π\nlet x = 0;\nprint 5 / x;", "/"),
            ("runtime", "let m = -9223372036854775808; print -m;", "-"),
            ("runtime", "assert 0;", "assert"),
            ("runtime", "print 1 && 3 % 0;", "%"),
            ("runtime", "print 0 || 1 / 0;", "/"),
            ("runtime", "print 9223372036854775807 + 1;", "+"),
            ("runtime", "print -9223372036854775807 - 2;", "-"),
            ("runtime", "print 4294967296 * 4294967296;", "*"),
            ("runtime", "print (-9223372036854775807 - 1) / -1;", "/"),
        )
        for phase, source, token in cases:
            start = source.rindex(token)
            for engine in (run, interpret):
                with self.subTest(engine=engine.__name__, source=source):
                    with self.assertRaises(ChalkError) as caught:
                        engine(source)
                    error = caught.exception
                    self.assertEqual(phase, error.phase)
                    self.assertEqual(start, error.span.start)
                    self.assertEqual(start + len(token), error.span.end)
