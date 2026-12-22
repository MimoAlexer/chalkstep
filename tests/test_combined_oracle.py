"""Cross-feature oracle. Compute the selected cells directly, without loop exits."""

from fractions import Fraction
from typing import NamedTuple
import unittest

from chalkstep import ChalkError, Machine, compile_source, format_source, interpret


LOW, HIGH = -(2**63), 2**63 - 1


class Rule(NamedTuple):
    scale: int
    divisor: int
    modulus: int
    period: int
    padding: int
    stop: int
    trap: str
    operator: str


RULES = (
    Rule(2, 3, -5, 2, 1, 3, "x / (x - x)", "/"),
    Rule(-3, 4, 7, 3, 2, 5, "x % (x - x)", "%"),
    Rule(5, -3, -7, 3, 1, 5, "9223372036854775807 + 1", "+"),
    Rule(-4, -5, 3, 2, 2, 3, "3037000500 * 3037000500", "*"),
    Rule(1, -2, 4, 2, 1, 5, "-(-9223372036854775808)", "-"),
    Rule(-2, 5, -3, 3, 2, 3, "-9223372036854775808 / -1", "/"),
)


def generate(rule):
    # The two guards should enter bomb on the same cell. Its second argument
    # must be evaluated even though the called function never reads it.
    guard = ("assert key != trap || bomb(cell);" if rule.period == 2 else
             "if key == trap && bomb(cell) { assert 0; }")
    return f"""// π — generated grid
fn first(a,b)=a;
fn bomb(x) = first(1, {rule.trap});
fn pair(x,y) = x * {rule.scale} + y;
fn cell(x,y) = pair(x,y) / {rule.divisor} + pair(y,x) % {rule.modulus};
fn accumulate(total,cell) = total + cell;
input rows; input width; input offset; input trap; input total;
let row = 0;
while row < rows {{
    row = row + 1;
    let offset = offset + row;
    let col = 0;
    while col < width {{
        col = col + 1;
        let key = 10 * row + col;
        if col > row + {rule.padding} {{
            let row = col;
            {{ let key = row; break; }}
        }}
        if (row + col) % {rule.period} == 3 % {rule.period} {{
            let key = -key;
            {{ let col = key; continue; }}
        }}
        let cell = cell(offset, col);
        {guard}
        total = accumulate(total,cell);
        print key; print cell;
    }}
    if row % 2 == 0 {{ let row = offset; continue; }}
    print -row;
    if row == {rule.stop} {{ let offset = row; break; }}
}}
print total; print offset;
"""


def value(rule, offset, row, col):
    base = offset + row
    quotient = int(Fraction(rule.scale * base + col, rule.divisor))
    dividend = rule.scale * col + base
    magnitude = abs(dividend) % abs(rule.modulus)
    return quotient + (-magnitude if dividend < 0 else magnitude)


def answer(rule, args, source):
    def fault(function, operator):
        start = source.index(operator, source.index("fn " + function + "("))
        return ("runtime", start, start + 1)

    height = min(args["rows"], rule.stop)
    total = args["total"]
    output = []
    for r in range(1, height + 1):
        width = min(args["width"], r + rule.padding)
        columns = (c for c in range(1, width + 1) if (r + c - 3) % rule.period)
        for c in columns:
            key = 10 * r + c
            if key == args["trap"]:
                return fault("bomb", rule.operator)
            amount = value(rule, args["offset"], r, c)
            total += amount
            if not LOW <= total <= HIGH:
                return fault("accumulate", "+")
            output.extend((key, amount))
        if r % 2:
            output.append(-r)
    return ((*output, total, args["offset"]), dict(args, row=height, total=total))


def inputs(rule):
    # Cell 11 always runs, 12 is skipped, 16 is clipped, and 71 is beyond
    # the last row. Cell 22 is reached after an inner loop has completed.
    first = value(rule, 64, 1, 1)
    edge = HIGH if first > 0 else LOW
    for rows, width, offset, trap, total in (
        (0, 6, -9, 11, HIGH), (7, 0, 2, 11, LOW),
        (7, 6, -17, 12, 0), (7, 6, 3, 16, 11), (7, 6, -3, 71, -8),
        (2, 4, 4, 11, 0), (7, 6, 0, 22, 3),
        (7, 6, 64, 0, edge), (7, 6, 64, 11, edge),
        (1, 1, 64, 0, edge - first),
    ):
        yield dict(rows=rows, width=width, offset=offset, trap=trap, total=total)


class CombinedOracle(unittest.TestCase):
    def test_generated_grids(self):
        for rule in RULES:
            compact = generate(rule)
            for source in (compact, format_source(compact)):
                programs = {
                    "reference": None,
                    "ordinary": compile_source(source),
                    "optimized": compile_source(source, optimize=True),
                }
                for args in inputs(rule):
                    expected = answer(rule, args, source)
                    for name, program in programs.items():
                        with self.subTest(rule=rule, args=args, engine=name,
                                          formatted=source != compact):
                            try:
                                if program is None:
                                    result = interpret(source, inputs=args, limit=5000)
                                else:
                                    result = Machine(program, inputs=args, limit=5000).run()
                            except ChalkError as error:
                                observed = (error.phase, error.span.start, error.span.end)
                            else:
                                observed = (result.output, result.globals)
                            self.assertEqual(expected, observed)
