"""Hand-derived results and debugger-visible invariants for propagated lets."""
import unittest

import chalkstep as c


CHAIN = """fn bad(q) = 9 / q;
input n;
let a = 2 * 3;
let b = a - 6;
let answer = b ? bad(n) : a + 1;
print answer; print b && bad(n); print !b || bad(n); print n;"""

SHADOW = """fn inc(x) = x + 1;
input n;
let x = 4;
{ let x = x + 1; x = x + n; print x; }
print inc(n); print x;"""

LOOP = """input n;
let x = 7;
while n {
    let y = x;
    { let x = y + 10; print x; }
    n = n - 1;
    if n == 1 { { x = x + 2; continue; } }
    if n == 0 { x = x + 3; break; }
    x = x - 1;
}
print x;"""


class PropagationOracleTests(unittest.TestCase):
    def check(self, source, n, output, globals_):
        pair = c.compare_optimization(source)
        self.assertEqual(pair.original.slots, pair.optimized.slots)
        inputs = {"n": n}
        ref = c.interpret(source, inputs=inputs, limit=1000)
        self.assertEqual((ref.output, ref.globals), (output, globals_))
        observations = []
        for program in (pair.original, pair.optimized):
            vm = c.Machine(program, inputs=inputs, limit=1000)
            markers = [i.span for i in program.code if i.op == "MARK"]
            events = [(e.op, e.start, e.end, e.write, e.printed) for e in vm.trace()
                      if e.write is not None or e.op in ("MARK", "SITE", "PRINT")]
            self.assertEqual((vm.output, vm.variables), (output, globals_))
            observations.append((markers, events))
        self.assertEqual(*observations)
        return pair

    def test_chains_skipped_calls_and_shadow_initializers(self):
        for n in (-3, 0, 5):
            with self.subTest(n=n):
                self.check(CHAIN, n, (7, 0, 1, n), dict(n=n, a=6, b=0, answer=7))
                self.check(SHADOW, n, (5 + n, n + 1, 4), dict(n=n, x=4))

    def test_rewrites_refer_to_reads_of_the_correct_slot(self):
        def sites(source):
            changes = c.compare_optimization(source).rewrites
            return [(r.operator, r.span.start, r.span.end) for r in changes if r.rule == "propagate"]

        outer = SHADOW.index("x + 1", SHADOW.index("{"))
        final = SHADOW.rindex("x;")
        self.assertCountEqual(sites(SHADOW), [("x", outer, outer + 1), ("x", final, final + 1)])
        self.assertCountEqual([name for name, _, _ in sites(CHAIN)], ["a", "a", "b", "b", "b", "answer"])
        optimized = c.compare_optimization(CHAIN).optimized
        self.assertFalse(optimized.frames)
        self.assertTrue({"JZ", "SITE", "DIV"}.isdisjoint(i.op for i in optimized.code))

    def test_writes_in_branches_and_after_a_prior_read(self):
        for body in ("if n { { x = 8; } }", "if !n {} else { { x = 8; } }",
                     "while n { { x = 8; break; } }"):
            source = "input n; let x = 3; print x; " + body + " print x;"
            for n in (0, 1):
                with self.subTest(body=body, n=n):
                    x = 8 if n else 3
                    pair = self.check(source, n, (3, x), dict(n=n, x=x))
                    self.assertFalse(any(r.rule == "propagate" for r in pair.rewrites))

    def test_reentered_let_is_not_a_constant_across_iterations(self):
        for n, output in enumerate(((7,), (17, 10), (17, 19, 12), (17, 16, 18, 11))):
            with self.subTest(n=n):
                self.check(LOOP, n, output, dict(n=0, x=output[-1]))

    def test_eager_arguments_and_fault_sites(self):
        base = ("// π\nfn first(a,b) = a; let z = 3 - 3; let lo = -9223372036854775808; "
                "let hi = 9223372036854775807; print 6; ")
        for tail in ("print first(8, 1 @/ z);", "print first(1 @/ z, hi + 1);",
                     "let unused = 9 @/ z;", "print 1 @/ z ? 5 : 5;",
                     "print hi @+ 1;", "print @-lo;", "print lo @/ -1;"):
            with self.subTest(tail=tail):
                pos = len(base) + tail.index("@")
                source = base + tail.replace("@", "")
                pair = c.compare_optimization(source)
                machines = [c.Machine(p) for p in (pair.original, pair.optimized)]
                for run in (lambda: c.interpret(source), *(vm.run for vm in machines)):
                    with self.assertRaises(c.ChalkError) as caught:
                        run()
                    err = caught.exception
                    message = "division by zero" if "@/ z" in tail else "signed 64-bit integer overflow"
                    self.assertEqual((err.phase, err.message, err.span),
                                     ("runtime", message, c.Span(pos, pos + 1)))
                self.assertEqual([vm.output for vm in machines], [(6,), (6,)])


if __name__ == "__main__":
    unittest.main()
