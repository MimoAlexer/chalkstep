"""Hand-derived FIFO visits, including transient facts lost at a later join."""
import unittest

import chalkstep as c


# Each pair is (stack height, sorted definite slots) on one visit.
EMPTY, ONE = (0, []), (1, [])
X, Y, XY = (0, [0]), (0, [1]), (0, [0, 1])
ONE_X, ONE_XY = (1, [0]), (1, [0, 1])


def new(pc):
    return (pc, "new", True)


def facts(state):
    return None if state is None else (state["height"], state["slots"])


class WorklistOracleTests(unittest.TestCase):
    def pages(self, source_or_program, expected, *, rejected=False):
        total = len(expected)
        for start, count in ((1, 256), (1, 1), (3, 3), (total - 1, 2), (total, 1), (total + 1, 1)):
            with self.subTest(start=start, count=count):
                log = c.VerificationLog(start=start, count=count)
                check = c.assemble if isinstance(source_or_program, str) else c.verify
                if rejected:
                    with self.assertRaises(c.ChalkError) as caught:
                        check(source_or_program, log=log)
                    self.assertEqual(caught.exception.phase, "verify")
                else:
                    check(source_or_program, log=log)
                report = log.report()
                following = start + count if start + count <= total else None
                self.assertEqual((report["visits"], report["start"], report["next_visit"]),
                                 (total, start, following))
                rows = []
                for i, row in enumerate(report["rows"], start):
                    self.assertEqual(row["visit"], i)
                    edges = []
                    for edge in row["edges"]:
                        self.assertIs(type(edge["queued"]), bool)
                        edges.append((edge["target"], edge["action"], edge["queued"]))
                    rows.append((row["pc"], row["op"], facts(row["before"]),
                                 facts(row["after"]), edges))
                self.assertEqual(rows, expected[start - 1:start - 1 + count])

    def test_narrow_a_join_that_is_already_queued(self):
        # PC 4 schedules 6. PC 5 removes y before 6 runs, with no duplicate visit.
        source = (".slot x\n.slot y\nINPUT 1\nINPUT 0\nPUSH 0\nJZ lose\nJUMP join\n"
                  "lose:\nCLEAR 1\njoin:\nMARK\nHALT")
        rows = [
            (0, "INPUT", EMPTY, Y, [new(1)]),
            (1, "INPUT", Y, XY, [new(2)]),
            (2, "PUSH", XY, ONE_XY, [new(3)]),
            (3, "JZ", ONE_XY, XY, [new(4), new(5)]),
            (4, "JUMP", XY, XY, [new(6)]),
            (5, "CLEAR", XY, X, [(6, "narrow", False)]),
            (6, "MARK", X, X, [new(7)]),
            (7, "HALT", X, X, []),
        ]
        self.pages(source, rows)
        self.pages(c.assemble(source), rows)

    def test_stable_loop_or_late_load_failure(self):
        source = (".slot x\nINPUT 0\nagain:\nMARK\nLOAD 0\nJZ done\n"
                  "{}\nJUMP again\ndone:\nHALT")
        head = [
            (0, "INPUT", EMPTY, X, [new(1)]),
            (1, "MARK", X, X, [new(2)]),
            (2, "LOAD", X, ONE_X, [new(3)]),
            (3, "JZ", ONE_X, X, [new(4), new(6)]),
        ]
        self.pages(source.format("MARK"), head + [
            (4, "MARK", X, X, [new(5)]),
            (6, "HALT", X, X, []),
            (5, "JUMP", X, X, [(1, "stable", False)]),
        ])
        self.pages(source.format("CLEAR 0"), head + [
            (4, "CLEAR", X, EMPTY, [new(5)]),
            (6, "HALT", X, X, []),
            (5, "JUMP", EMPTY, EMPTY, [(1, "narrow", True)]),
            (1, "MARK", EMPTY, EMPTY, [(2, "narrow", True)]),
            (2, "LOAD", EMPTY, None, []),
        ], rejected=True)

    def test_conflicting_return_to_entry(self):
        code = (("PUSH", 1), ("JZ", 4), ("PUSH", 2), ("JUMP", 0), ("HALT", None))
        p = c.Program("", tuple(c.Instruction(op, arg, c.Span(0, 0)) for op, arg in code), ())
        self.pages(p, [
            (0, "PUSH", EMPTY, ONE, [new(1)]),
            (1, "JZ", ONE, EMPTY, [new(2), new(4)]),
            (2, "PUSH", EMPTY, ONE, [new(3)]),
            (4, "HALT", EMPTY, EMPTY, []),
            (3, "JUMP", ONE, ONE, [(0, "conflict", False)]),
        ], rejected=True)

    def test_coincident_jz_edges_are_processed_once(self):
        self.pages("PUSH 0\nJZ done\ndone:\nHALT", [
            (0, "PUSH", EMPTY, ONE, [new(1)]),
            (1, "JZ", ONE, EMPTY, [new(2)]),
            (2, "HALT", EMPTY, EMPTY, []),
        ])


if __name__ == "__main__":
    unittest.main()
