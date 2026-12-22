"""Finite-grid witnesses derived without mutation, comparison or ranking helpers."""
from itertools import product
import json
import unittest

from chalkstep import compile_source, load_cases, mutate, run_suite, strengthen


SOURCE = """input z;
input a;
print a+z;
print z-a;
print z&&a&&a;
print a<2;
print z>=-2;
print a<=9;
print a==z;"""
DOMAINS = {"z": (-2, 2), "a": (-2, 2)}
# Stable by increasing radius, then coordinate order a, z, positive before negative.
AXIS = (0, 1, -1, 2, -2)
GRID = [(a, z) for radius in range(5) for a, z in product(AXIS, repeat=2)
        if abs(a) + abs(z) == radius]


def suite(inputs, **expectation):
    seed = {"name": "seed", "inputs": inputs, **expectation}
    return json.dumps({"format": "chalkstep-tests/1", "cases": [seed]})


def answer(a, z):
    return [a + z, z - a, int(bool(z and a)), int(a < 2), int(z >= -2), 1, int(a == z)]


SEED = suite({"z": 0, "a": 0}, output=answer(0, 0))
# Each predicate is precisely where its isolated change alters the answer.
# Both logical changes differ only at a != 0 and z == 0. Re-parsing the
# first replacement as z || (a && a) would incorrectly choose (0, 1).
SURVIVORS = (
    (3, 8, "+", "-", lambda a, z: z != 0),
    (4, 8, "-", "+", lambda a, z: a != 0),
    (5, 8, "&&", "||", lambda a, z: a != 0 and z == 0),
    (5, 11, "&&", "||", lambda a, z: a != 0 and z == 0),
    (6, 8, "<", "<=", lambda a, z: a == 2),
    (7, 8, ">=", ">", lambda a, z: z == -2),
    (8, 8, "<=", "<", lambda a, z: a == 9),
)


def steps(a, z, location=None):
    # 36 steps outside line 5, plus 7 for both short-circuit minima.
    # AND takes two extra steps if true on entry. OR always takes one extra.
    first = (z or a) if location == (5, 8) else (z and a)
    return (43 + (1 if location == (5, 8) else 2 * bool(z))
            + (1 if location == (5, 11) else 2 * bool(first)))


class StrengthenOracle(unittest.TestCase):
    def replay(self, source, original, report, remaining):
        saved = report["suite"]
        old, new = load_cases(original), load_cases(saved)
        self.assertEqual(new[:len(old)], old)
        additions = new[len(old):]
        self.assertEqual([(c.name, c.inputs) for c in additions],
                         [(s["name"], s["inputs"]) for s in report["suggestions"]])
        self.assertEqual(run_suite(compile_source(source), saved)["summary"]["passed"], len(new))
        self.assertEqual(mutate(source, saved)["summary"]["survived"], remaining)
        return additions

    def test_first_witness_grouping_deduplication_and_capture(self):
        result = strengthen(SOURCE, SEED, DOMAINS, capture=True)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["survey"]["summary"]["survived"], 7)
        self.assertEqual(len(result["searches"]), len(SURVIVORS))
        total = 9 * 43 + 2  # Baseline, eight mutations and two extra OR steps.
        expected = []
        for row, (line, col, old, new, differs) in zip(result["searches"], SURVIVORS):
            with self.subTest(line=line, column=col):
                self.assertEqual((row["line"], row["column"], row["original"],
                                  row["replacement"]), (line, col, old, new))
                cost = 0
                for i, (a, z) in enumerate(GRID, 1):
                    cost += steps(a, z) + steps(a, z, (line, col))
                    if differs(a, z):
                        self.assertEqual(row["status"], "different")
                        self.assertEqual(row["inputs"], {"a": a, "z": z})
                        if row["inputs"] not in expected:
                            expected.append(row["inputs"])
                        break
                else:
                    self.assertEqual(row["status"], "agree")
                self.assertEqual((row["cases"], row["compared"], row["steps"]), (25, i, cost))
                total += cost
        summary = result["summary"]
        self.assertEqual((summary["found"], summary["agree"], summary["steps"]), (6, 1, total))
        self.assertEqual(summary["suggested"], 4)
        additions = self.replay(SOURCE, SEED, result, 1)
        self.assertEqual(len(additions), 4)
        self.assertCountEqual([c.inputs for c in additions], expected)
        for case in additions:
            self.assertEqual(case.output, tuple(answer(**case.inputs)))
        partial = strengthen(SOURCE, SEED, DOMAINS, capture=True, total_limit=total - 1)
        self.assertEqual(partial["status"], "inconclusive")
        self.assertNotIn("suite", partial)

    def test_failed_baseline_skips_search(self):
        bad = suite({"z": 0, "a": 0}, output=[])
        result = strengthen(SOURCE, bad, DOMAINS, capture=True)
        self.assertEqual(result["status"], "baseline-failed")
        self.assertEqual((result["searches"], result["suggestions"]), ([], []))
        self.assertNotIn("suite", result)

    def test_exact_globals_can_distinguish_equal_output(self):
        source, domains = "input x; let y=x+x; print 7;", {"x": (-1, 1)}
        seed = suite({"x": 0}, output=[7])
        plain = strengthen(source, seed, domains, capture=True)
        self.assertEqual(plain["searches"][0]["status"], "agree")
        self.assertNotIn("suite", plain)
        exact = strengthen(source, seed, domains, include_globals=True, capture=True)
        case, = self.replay(source, seed, exact, 0)
        self.assertTrue(case.exact_bindings)
        self.assertEqual((case.inputs, case.bindings), ({"x": 1}, {"x": 1, "y": 2}))

    def test_fault_capture_and_transactional_observation(self):
        domains = {"x": (-1, 1)}
        source = "input x; print x; print 6/x;"
        seed = suite({"x": 1}, output=[1, 6])
        result = strengthen(source, seed, domains, capture=True)
        case, = self.replay(source, seed, result, 0)
        self.assertEqual(case.inputs, {"x": 0})
        self.assertEqual(case.error["phase"], "runtime")
        self.assertEqual(case.error["message"], "division by zero")
        # A change to the earlier print is invisible if both runs then fault.
        source = "input x; print 2+x; print 8/0;"
        seed = suite({"x": 0}, error={"phase": "runtime"})
        result = strengthen(source, seed, domains, capture=True)
        search, = result["searches"]
        self.assertEqual((search["original"], search["status"], search["compared"]),
                         ("+", "agree", 3))
        self.assertNotIn("suite", result)


if __name__ == "__main__":
    unittest.main()
