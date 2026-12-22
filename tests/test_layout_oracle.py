"""Layout invariants using hand-separated tokens and independent arithmetic."""
import re
import unittest

from chalkstep import Machine, compile_source, interpret


# Spaces separate *tokens*, not intended formatting. In particular, the
# contextual keyword fn is also a legal variable name in this program.
WORDS = """
fn edge ( ) = 0002 ;
input bound ;
fn mix ( x , y ) = ( - - x * edge ( ) - - y ) / 2 ;
let fn = 000 ;
let i = 0 ;
while i < bound {
    i = i + 1 ;
    if i == 2 { continue ; }
    if i > 6 { break ; }
    let v = mix ( i , edge ( ) ) ;
    if ! ! ( i % 2 != 0 ) && v >= 2 && i <= 6 || 0 && 1 / 0 {
        { let v = - - v + ( 3 - 2 ) ; fn = fn + v ; }
    } else {
        fn = fn - v ;
    }
}
assert bound < 1 || i >= 1 ;
print fn ;
print i ;
print - 9223372036854775808 ;
""".split()
PLAIN = " ".join(WORDS)

# mix(i, 2) is i + 1. Odd indices add i + 2; even indices subtract
# i + 1. Index 2 is skipped and index 7 stops before changing fn.
CASES = {0: (0, 0), 5: (3 + 5 - 5 + 7, 5), 8: (3 + 5 - 5 + 7 - 7, 7)}


def variants():
    yield "plain", PLAIN
    # First annotate every gap. Then cycle through sparse placements so
    # every gap is also tested with ordinary code on adjacent boundaries.
    for stride in (1, 7):
        for phase in range(stride):
            newline = "\r\n" if phase % 2 == 0 else "\n"
            pieces = [newline]
            for gap in range(len(WORDS) + 1):
                previous = WORDS[gap - 1] if gap else ""
                if gap % stride == phase:
                    # A division sign must stay separate from a following //.
                    if previous == "/" or gap % 3 == 0:
                        pieces.append("\t")
                    pieces.append(f"// gap {gap} λ fn fake(x) = x != 0; }} else {{ // break")
                    if gap < len(WORDS):
                        pieces.append(newline * (2 if gap % 4 == 0 else 1))
                elif gap:
                    pieces.append(("\t", " ", newline * 2, "  ")[gap % 4])
                if gap < len(WORDS):
                    pieces.append(WORDS[gap])
            yield f"stride={stride} phase={phase}", "".join(pieces)


def sequence(source):
    """Keep original spelling and comment positions without importing the lexer."""
    result = []
    for line in source.split("\n"):
        code, marker, body = line.removesuffix("\r").partition("//")
        result.extend(re.findall(r"[A-Za-z_][A-Za-z_0-9]*|[0-9]+|==|!=|<=|>=|&&|\|\||\S", code))
        if marker:
            result.append(marker + body)
    return result


def instructions(program):
    return [(instruction.op, instruction.arg) for instruction in program.code]


class LayoutOracleTests(unittest.TestCase):
    def test_original_fixtures(self):
        for label, source in variants():
            with self.subTest(layout=label):
                self.assertEqual([t for t in sequence(source) if not t.startswith("//")], WORDS)
                for bound, (score, index) in CASES.items():
                    result = interpret(source, inputs={"bound": bound})
                    self.assertEqual(result.output, (score, index, -(1 << 63)))

    def test_format_keeps_tokens_comments_and_program(self):
        from chalkstep import format_source

        for label, source in variants():
            with self.subTest(layout=label):
                formatted = format_source(source)
                self.assertEqual(sequence(formatted), sequence(source))
                self.assertEqual(format_source(formatted), formatted)
                for optimize in (False, True):
                    before = compile_source(source, optimize=optimize)
                    after = compile_source(formatted, optimize=optimize)
                    self.assertEqual(instructions(after), instructions(before))
                    for bound, (score, index) in CASES.items():
                        result = Machine(after, inputs={"bound": bound}).run()
                        self.assertEqual(result.output, (score, index, -(1 << 63)))
                        self.assertEqual(result.globals, {"bound": bound, "fn": score, "i": index})
