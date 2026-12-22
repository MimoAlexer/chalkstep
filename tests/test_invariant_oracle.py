"""Check invariant accounting using sums and a hand-enumerated input order."""

import unittest

import chalkstep as c


DOMAIN = {"n": (0, 4), "bias": (-2, 2)}
LOOP = c.compile_source("""input n;
input bias;
let i = 0;
let sum = bias;
while i < n {
    i = i + 1; sum = sum + i;
}
print sum;""")
CALLS = c.compile_source("""fn inc(x) = x + 1;
input x;
print inc(x) + inc(x + 1);""")
TRIANGLE = "2 * (sum - bias) == i * (i + 1)"


def grid():
    # Within a fixed radius bias is the first alphabetical coordinate,
    # with positive values preceding their negative counterparts.
    for distance in range(7):
        for bias in (0, 1, -1, 2, -2):
            n = distance - abs(bias)
            if 0 <= n <= 4:
                yield dict(n=n, bias=bias)


def first_forbidden(value):
    # The header is reached once before each body and once more on exit.
    # Ten initial commits, 16 per loop, nine for the final test/print/halt.
    steps = checks = 0
    for completed, args in enumerate(grid()):
        for i in range(args["n"] + 1):
            checks += 1
            if args["bias"] + i*(i+1)//2 == value:
                tick = 11 + 16*i
                return ((25, completed, checks, steps + tick - 1),
                        (args, 10, tick, i+1, dict(args, i=i, sum=value)))
        steps += 19 + 16*args["n"]
    raise AssertionError("fixture requires a reachable sum")


class InvariantOracle(unittest.TestCase):
    def counts(self, report, status, counts):
        self.assertEqual(status, report["status"])
        self.assertEqual(counts, tuple(report[k] for k in ("cases", "completed", "checks", "steps")))

    def witness(self, report, expected, op="MARK", stack=()):
        row = report["witness"]
        keys = ("inputs", "pc", "step", "hit", "variables")
        self.assertEqual(expected, tuple(row[k] for k in keys))
        vm = c.restore_session(report["session"])
        args, pc, step, _, variables = expected
        self.assertEqual((args, pc, step - 1, variables, stack),
                         (vm.inputs, vm.pc, vm.steps, vm.variables, vm.stack))
        event = vm.step()
        self.assertEqual((op, pc, step), (event.op, event.pc, event.step))

    def test_all_headers_and_unreached_body(self):
        for predicate in (TRIANGLE, "i == 0 || (sum - bias) / i > 0"):
            report = c.check_invariant(LOOP, 5, predicate, DOMAIN)
            self.counts(report, "holds", (25, 25, 75, 1275))
            self.assertIsNone(report["witness"])
        fixed = dict(DOMAIN, n=(0, 0))
        report = c.check_invariant(LOOP, 6, "0", fixed)
        self.counts(report, "unreached", (5, 5, 0, 95))
        self.assertIsNone(report["witness"])

    def test_minimal_failure_and_restorable_hit(self):
        for forbidden in range(-2, 13):
            with self.subTest(forbidden=forbidden):
                counts, witness = first_forbidden(forbidden)
                report = c.check_invariant(LOOP, 5, f"sum != {forbidden}", DOMAIN, session=True)
                self.counts(report, "counterexample", counts)
                self.witness(report, witness)

    def test_multiple_stops_on_one_line(self):
        report = c.check_invariant(LOOP, 6, TRIANGLE, DOMAIN, session=True)
        self.counts(report, "counterexample", (25, 1, 2, 39))
        self.witness(report, (dict(n=1, bias=0), 20, 21, 2, dict(n=1, bias=0, i=1, sum=0)))
        report = c.check_invariant(CALLS, 1, "x == 0", {"x": (0, 0)}, session=True)
        self.counts(report, "counterexample", (1, 0, 2, 14))
        self.witness(report, ({"x": 0}, 14, 15, 2, {"x": 1}), op="SITE", stack=(1,))

    def test_unbound_and_arithmetic_probe_failures(self):
        report = c.check_invariant(LOOP, 4, "sum >= 0", DOMAIN, session=True)
        self.counts(report, "undefined", (25, 0, 1, 7))
        self.witness(report, (dict(n=0, bias=0), 7, 8, 1, dict(n=0, bias=0, i=0)))
        report = c.check_invariant(LOOP, 5, "i < 2 || 1 / (i - 2)", DOMAIN, session=True)
        self.counts(report, "undefined", (25, 4, 8, 134))
        self.witness(report, (dict(n=2, bias=0), 10, 43, 3, dict(n=2, bias=0, i=2, sum=3)))

    def test_guest_fault_and_work_caps(self):
        guest = c.compile_source("input n;\nprint 9 / n;")
        report = c.check_invariant(guest, 2, "n == 0", {"n": (-1, 1)})
        self.counts(report, "fault", (3, 0, 1, 5))
        self.assertEqual((5, 6), (report["witness"]["pc"], report["witness"]["step"]))
        for options, expected in ((dict(limit=4), (25, 0, 0, 4)),
                                  (dict(total_limit=19), (25, 1, 1, 19))):
            report = c.check_invariant(LOOP, 5, TRIANGLE, DOMAIN, **options)
            self.counts(report, "inconclusive", expected)
        report = c.check_invariant(LOOP, 5, TRIANGLE, DOMAIN, max_checks=2)
        self.assertEqual(("inconclusive", 2), (report["status"], report["checks"]))
        noisy = c.compile_source("input n;\nprint n;\nprint n;")
        report = c.check_invariant(noisy, 2, "1", {"n": (0, 0)}, output_limit=1)
        self.counts(report, "inconclusive", (1, 0, 1, 7))
