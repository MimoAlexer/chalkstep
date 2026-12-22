"""Independent witness ordering, transactional observations and work accounting."""
from itertools import product
import unittest

from chalkstep import ChalkError, compare_programs, compile_source


def ordered_rows(domains):
    """Materialize this tiny Cartesian product. Rank each coordinate 0,+1,-1,..."""
    names = sorted(domains)
    axes = [range(domains[k][0], domains[k][1] + 1) for k in names]

    def rank(point):
        return sum(map(abs, point)), tuple(2 * abs(v) + (v < 0) for v in point)

    return [dict(zip(names, p)) for p in sorted(product(*axes), key=rank)]


class CompareOracle(unittest.TestCase):
    def check(self, result, status, cases, compared, steps, inputs=None):
        self.assertEqual((result["status"], result["cases"], result["compared"],
                          result["steps"]), (status, cases, compared, steps))
        if status == "different":
            self.assertEqual(result["inputs"], inputs)

    def test_brute_force_first_witness(self):
        # Domain insertion order, declaration order and name order all differ.
        domains = {"m": (-1, 2), "z": (-3, 1), "a": (-2, 3)}
        rows = ordered_rows(domains)
        prefix = "input z; input a; input m; "
        left = compile_source(prefix + "print 0;")
        for target in range(-10, 11):
            with self.subTest(target=target):
                right = compile_source(prefix + f"print 2 * a - m + z == {target};")
                first = next((i for i, r in enumerate(rows)
                              if 2*r["a"] - r["m"] + r["z"] == target), None)
                # Every instruction in these straight-line programs commits.
                per_pair = len(left.code) + len(right.code)
                report = compare_programs(left, right, domains)
                if first is None:
                    self.check(report, "agree", 120, 120, 120 * per_pair)
                else:
                    self.check(report, "different", 120, first + 1, (first + 1) * per_pair,
                               rows[first])

    def test_signed_boundaries_and_domain_cap(self):
        low, high = -(1 << 63), (1 << 63) - 1
        left = compile_source("input x; print 0;")
        for lo, hi, target in ((low, low + 1, low), (high - 1, high, high)):
            right = compile_source(f"input x; print x == {target};")
            report = compare_programs(left, right, {"x": (lo, hi)})
            self.check(report, "different", 2, 2, 2 * (len(left.code) + len(right.code)),
                       {"x": target})
        self.check(compare_programs(left, left, {"x": (-2048, 2047)}),
                   "agree", 4096, 4096, 8192 * len(left.code))
        for axis in ((-2048, 2048), (low, high)):
            with self.assertRaises((ChalkError, ValueError)):
                compare_programs(left, left, {"x": axis})

    def test_transactional_faults_and_zero_dimensional_domain(self):
        # Each run first prints a different value, then faults after three
        # more committed instructions. Fault locations and earlier output vary.
        a = compile_source("print 1; print 7 / 0;")
        b = compile_source("print 2;\nprint 3 % 0;")
        c = compile_source("assert 0;")
        self.check(compare_programs(a, b, {}), "agree", 1, 1, 12)
        self.check(compare_programs(a, c, {}), "different", 1, 1, 8, {})
        self.check(compare_programs(a, compile_source("print 1;"), {}),
                   "different", 1, 1, 10, {})

    def test_equal_output_with_different_globals(self):
        a = compile_source("input x; print x;")
        b = compile_source("input x; print x; x = -x;")
        domains = {"x": (-1, 1)}
        cost = len(a.code) + len(b.code)
        self.check(compare_programs(a, b, domains), "agree", 3, 3, 3 * cost)
        self.check(compare_programs(a, b, domains, include_globals=True),
                   "different", 3, 2, 2 * cost, {"x": 1})

    def test_budget_must_cover_both_halts(self):
        a = compile_source("input x; print x;")   # 6 steps
        b = compile_source("input x; print -x;")  # 7 steps
        domains = {"x": (-1, 1)}
        # The first row agrees at zero. A different print is available on the
        # second row at 25 steps, but the right-hand HALT still needs one step.
        for budget, done in ((6, 0), (13, 1), (25, 1)):
            self.check(compare_programs(a, b, domains, total_limit=budget),
                       "inconclusive", 3, done, budget)
        self.check(compare_programs(a, b, domains, total_limit=26),
                   "different", 3, 2, 26, {"x": 1})
        self.check(compare_programs(a, b, domains, limit=6), "inconclusive", 3, 0, 12)


if __name__ == "__main__":
    unittest.main()
