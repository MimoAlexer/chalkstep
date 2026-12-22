"""An exhaustive coverage oracle independent of the search and its ranking."""
from itertools import product
import json
import unittest

from chalkstep import ChalkError, Machine, Profile, compile_source, cover_inputs


def candidates(program, domains, limit):
    """Accumulate facts privately until a run reaches HALT. Failed prefixes vanish."""
    names = sorted(domains)
    axes = [range(domains[k][0], domains[k][1] + 1) for k in names]
    successes = {}
    for values in product(*axes):
        row = dict(zip(names, values))
        facts = set()
        try:
            for event in Machine(program, inputs=row, limit=limit).trace():
                if event.op in {"MARK", "SITE"}:
                    facts.add((event.pc, "statement"))
                elif event.op == "JZ":
                    # Both edges can lead to the same PC.
                    facts.add((event.pc, "zero" if event.before[-1] == 0 else "nonzero"))
        except ChalkError as error:
            if error.phase not in ("runtime", "limit"):
                raise
        else:
            successes[tuple(sorted(row.items()))] = facts
    return successes


class CoverOracle(unittest.TestCase):
    def check_cover(self, source, domains, *, complete, limit=100000, cap=None):
        program = compile_source(source)
        eligible = candidates(program, domains, limit)
        expected = set().union(*eligible.values())
        options = {"limit": limit}
        if cap is not None:
            options["max_cases"] = cap
        report = cover_inputs(program, domains, **options)
        self.assertIsInstance(report["search"], dict)
        self.assertEqual(json.loads(json.dumps(report)), report)
        rows = report["rows"]
        self.assertIsInstance(rows, list)
        repeated = cover_inputs(program, dict(reversed(domains.items())), **options)
        self.assertEqual(rows, repeated["rows"])

        selected = []
        replay = Profile(program)
        for row in rows:
            self.assertIs(type(row), dict)
            self.assertTrue(all(type(x) is int for x in row.values()))
            key = tuple(sorted(row.items()))
            self.assertIn(key, eligible)
            selected.append(eligible[key])
            replay.run(inputs=row, limit=limit)

        # Match identities as well as totals. A successful empty program needs
        # a single representative even though it covers no source sites.
        if cap is None:
            self.assertEqual(set().union(*selected), expected)
        else:
            self.assertLessEqual(len(rows), cap)
        if not expected:
            self.assertEqual(len(rows), int(bool(eligible)))
        else:
            for i, facts in enumerate(selected):
                others = set().union(*selected[:i], *selected[i+1:])
                self.assertTrue(facts - others, f"redundant row {rows[i]}")

        summary = replay.report()["summary"]
        self.assertIs(summary["complete"], complete)
        for key in ("statements_covered", "statements_total", "outcomes_covered",
                    "outcomes_total", "complete"):
            self.assertEqual(report["summary"][key], summary[key], key)
        return rows

    def test_same_destination_still_has_two_outcomes(self):
        rows = self.check_cover("input x; if x {}", {"x": (-2, 2)}, complete=True)
        self.assertEqual(len(rows), 2)
        self.assertEqual({bool(r["x"]) for r in rows}, {False, True})

    def test_loop_and_separate_inlined_short_circuit_sites(self):
        source = """
            fn odd(x) = x % 2 != 0;
            input n;
            input gate;
            while n > 0 {
                if odd(n) && (gate || odd(n - 1)) { print n; }
                n = n - 1;
            }
            print gate || odd(n);
        """
        self.check_cover(source, {"n": (0, 4), "gate": (0, 1)}, complete=True)

    def test_faults_and_unreachable_arms_never_contribute(self):
        source = """
            input n;
            if n < 0 { print 9; assert 0; }
            if n == 0 { print 4; print 10 / n; }
            if n == 7 { print 7; }
            print n;
        """
        self.check_cover(source, {"n": (-2, 3)}, complete=False)
        self.check_cover("assert 0;", {}, complete=False)
        self.check_cover("input n; if !n { while 1 {} } print n;", {"n": (-1, 1)},
                         complete=False, limit=30)
        self.assertEqual(self.check_cover("", {}, complete=True), [{}])

    def test_initial_greedy_winner_becomes_redundant(self):
        # Zero takes both long arms and must win the first greedy choice.
        # Each sign then adds a unique skipped arm. Together they subsume zero.
        source = "input x; if x <= 0 {print 1; print 2;} if x >= 0 {print 3; print 4;}"
        domains = {"x": (-1, 1)}
        first = self.check_cover(source, domains, complete=False, cap=1)
        self.assertEqual(first, [{"x": 0}])
        all_rows = self.check_cover(source, domains, complete=True)
        self.assertCountEqual(all_rows, [{"x": -1}, {"x": 1}])


if __name__ == "__main__":
    unittest.main()
