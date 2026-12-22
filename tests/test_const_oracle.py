"""Check immutable bindings independently of the spelling of ordinary names."""

from itertools import product
import re
import unittest

import chalkstep as c


LOOP = """
fn const(const) = const * 2;
input const;
input length;
const base = const(const);
let i = 0;
let total = 0;
while i < length {
    const row = base + i;
    i = i + 1;
    if i % 2 == 0 { const skipped = row; continue; }
    { let row = row + 1; row = row + 1; print row; }
    total = total + row;
}
print base;
print total;
"""

# Brackets mark the assignment, not the declaration or initializer.
REJECT = (
    "// π\nconst value = 3; [value] = value;",
    "const key = 1; if 0 { [key] = 7; }",
    "const x = 1; while 0 { [x] = 2; }",
    "let x = 1; { const x = x+1; if 1 {} else { [x] = 0; } }",
    "const saved = 1; { let saved = 2; saved = 3; } [saved] = 4;",
    "const const = 9; [const] = 42;",
)


def mutable(source):
    # Only turn the declaration introducer into let. A name may itself be const.
    return re.sub(r"\bconst(?=\s+[a-zA-Z_]\w*\s*=)", "let", source)


def examples():
    for number, length in product((-7, 0, 9), (0, 1, 2, 5, 8)):
        args = {"const": number, "length": length}
        base, count = 2 * number, (length + 1) // 2
        total = count * (base + count - 1)
        printed = tuple(base + 2*j + 2 for j in range(count))
        yield LOOP, args, (*printed, base, total), dict(args, base=base, i=length, total=total)
    yield "let const=42; const=1; print const;", {}, (1,), {"const": 1}
    yield "const const = -9223372036854775808; print const;", {}, (-(2**63),), {"const": -(2**63)}
    yield ("fn const(const)=const+2; input const; const = const(const); print const;",
           {"const": 4}, (6,), {"const": 6})
    yield ("let x=10; { const x=x+1; { const x=x+2; print x; } print x; } "
           "x=x+10; print x;", {}, (13, 11, 20), {"x": 20})


class ConstOracle(unittest.TestCase):
    def test_let_controls(self):
        for source, args, output, final in examples():
            control = c.interpret(mutable(source), inputs=args)
            self.assertEqual((output, final), (control.output, control.globals))
        for marked in REJECT:
            c.compile_source(mutable(marked.replace("[", "").replace("]", "")))

    def test_binding_values_and_scope(self):
        for source, args, output, final in examples():
            with self.subTest(source=source, args=args):
                results = [c.interpret(source, inputs=args)]
                for optimize in (False, True):
                    program = c.compile_source(source, optimize=optimize)
                    results.append(c.Machine(program, inputs=args).run())
                for result in results:
                    self.assertEqual((output, final), (result.output, result.globals))

    def test_forbidden_writes_are_static(self):
        for marked in REJECT:
            source = marked.replace("[", "").replace("]", "")
            expected = ("resolve", marked.index("["), marked.index("]") - 1)
            for mode in ("reference", "ordinary", "optimized"):
                with self.subTest(source=source, mode=mode):
                    with self.assertRaises(c.ChalkError) as caught:
                        if mode == "reference":
                            c.interpret(source)
                        else:
                            c.compile_source(source, optimize=mode == "optimized")
                    error = caught.exception
                    self.assertEqual(expected, (error.phase, error.span.start, error.span.end))

    def test_console_transactions_and_undo(self):
        for optimized in (False, True):
            with self.subTest(optimized=optimized):
                shell = c.Console(optimize=optimized)
                shell.submit("let n = 4")
                shell.submit("const saved = n + 1")
                self.assertEqual((5,), shell.submit("n = 9; print saved;").output)
                self.assertEqual((5,), c.interpret(shell.source).output)
                before = shell.count, shell.source, shell.variables
                budget = shell.remaining
                entry = "n = 0; print n; if 0 { saved = 5; }"
                with self.assertRaises(c.ChalkError) as caught:
                    shell.submit(entry)
                error = caught.exception
                self.assertEqual(("resolve", "saved"),
                                 (error.phase, entry[error.span.start:error.span.end]))
                self.assertEqual(before, (shell.count, shell.source, shell.variables))
                self.assertEqual(budget, shell.remaining)
                with self.assertRaises(c.ChalkError) as caught:
                    shell.submit("n = 0; const temp = 3; print temp; assert 0;")
                self.assertEqual("runtime", caught.exception.phase)
                self.assertEqual(before, (shell.count, shell.source, shell.variables))
                self.assertLess(shell.remaining, budget)
                shell.submit("let temp = 1; temp = 2;")  # failed declaration left no lock
                shell.undo()
                shell.undo()  # restore n = 4, retaining the immutable binding
                self.assertEqual({"n": 4, "saved": 5}, shell.variables)
                with self.assertRaises(c.ChalkError) as caught:
                    shell.submit("saved = 7;")
                self.assertEqual("resolve", caught.exception.phase)
                shell.undo()  # remove saved itself
                result = shell.submit("let saved = 2; saved = saved + 1; print saved;")
                self.assertEqual((3,), result.output)
