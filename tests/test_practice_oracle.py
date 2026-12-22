"""Hand-calculated practice keys. No question generator or preview used here."""

import unittest

from chalkstep import ChalkError, assemble


LOOP = """.slot n
INPUT 0
loop:
LOAD 0
JZ done
LOAD 0
PUSH 2
MUL
NEG
PUSH 0
LT
ASSERT
LOAD 0
PUSH 1
SUB
STORE 0
JUMP loop
done:
PUSH 0
NOT
BOOL
ASSERT
HALT"""


def key(n):
    # PC 1 through 14 execute once per positive value. The final JZ skips
    # the body, landing at PC 15. Steps are one-based, PCs are zero-based.
    for i in range(n):
        t, v = 14*i, n-i
        yield t+3, 2, "JZ", (v,), "3"
        yield t+6, 5, "MUL", (v, 2), str(2*v)
        yield t+7, 6, "NEG", (2*v,), str(-2*v)
        yield t+9, 8, "LT", (-2*v, 0), "1"
        yield t+10, 9, "ASSERT", (1,), "ok"
        yield t+13, 12, "SUB", (v, 1), str(v-1)
    t = 14*n
    yield t+3, 2, "JZ", (0,), "15"
    yield t+5, 16, "NOT", (0,), "1"
    yield t+6, 17, "BOOL", (1,), "1"
    yield t+7, 18, "ASSERT", (1,), "ok"


def rows(deck):
    return [(q.step, q.pc, q.op, q.before, q.answer) for q in deck.questions]


class PracticeOracle(unittest.TestCase):
    def test_loop_in_each_focus(self):
        from chalkstep import practice

        program = assemble(LOOP)
        for n in (0, 1, 2):
            for focus in ("mixed", "branch", "stack"):
                with self.subTest(n=n, focus=focus):
                    deck = practice(program, inputs={"n": n}, focus=focus, count=16)
                    want = [r for r in key(n) if focus == "mixed" or
                            (r[2] in ("JZ", "ASSERT")) == (focus == "branch")]
                    self.assertEqual(want, rows(deck))
        self.assertEqual(list(key(2))[:10], rows(practice(program, inputs={"n": 2})))

    def test_binary_values_with_an_untouched_lower_operand(self):
        from chalkstep import practice

        expected = {"ADD": -4, "SUB": -10, "MUL": -21, "DIV": -2, "MOD": -1,
                    "EQ": 0, "NE": 1, "LT": 1, "LE": 1, "GT": 0, "GE": 0}
        for op, value in expected.items():
            source = f"PUSH 19\nPUSH -7\nPUSH 3\n{op}\nADD\nPRINT\nHALT"
            deck = practice(assemble(source), focus="stack", count=1)
            self.assertEqual([(4, 3, op, (19, -7, 3), str(value))], rows(deck))

    def test_included_fault_and_propagation(self):
        from chalkstep import practice

        loop = assemble(LOOP)
        deck = practice(loop, inputs={"n": -1}, focus="branch")
        self.assertEqual([(3, 2, "JZ", (-1,), "3"), (10, 9, "ASSERT", (0,), "fault")],
                         rows(deck))
        # Stopping at the requested count must not visit the following ASSERT.
        short = practice(loop, inputs={"n": -1}, focus="stack", count=3)
        self.assertEqual((9, 8, "LT", (2, 0), "0"), rows(short)[-1])
        bad = assemble("PUSH -7\nPUSH 3\nDIV\nPUSH 0\nMOD\nPRINT\nHALT")
        self.assertEqual([(3, 2, "DIV", (-7, 3), "-2"), (5, 4, "MOD", (-2, 0), "fault")],
                         rows(practice(bad)))
        noisy = assemble("PUSH 3\nPRINT\nPUSH 4\nPRINT\nHALT")
        for program, options, phase in (
            (loop, dict(inputs={"n": -1}, focus="stack"), "runtime"),
            (bad, dict(focus="branch"), "runtime"),
            (bad, dict(limit=2), "limit"),
            (noisy, dict(output_limit=1), "limit"),
        ):
            with self.assertRaises(ChalkError) as caught:
                practice(program, **options)
            self.assertEqual(phase, caught.exception.phase)

    def test_hidden_key_and_grading(self):
        from chalkstep import practice

        deck = practice(assemble(LOOP), inputs={"n": 1}, focus="branch")
        self.assertIs(type(deck.questions), tuple)
        with self.assertRaises((AttributeError, TypeError)):
            deck.questions = ()
        public = deck.sheet()["questions"]
        self.assertEqual(4, len(public))
        for item in public:
            self.assertTrue({"answer", "explanation"}.isdisjoint(item))
        fields = ("total", "answered", "correct", "wrong", "remaining")
        for answers, status, counts in (
            (["3", "ok"], "incomplete", (4, 2, 2, 0, 2)),
            (["15", "ok", "15", "ok"], "fail", (4, 4, 3, 1, 0)),
            (["3", "ok", "15", "ok"], "pass", (4, 4, 4, 0, 0)),
        ):
            report = deck.grade(answers)
            self.assertEqual(status, report["status"])
            self.assertEqual(counts, tuple(report["summary"][k] for k in fields))
        empty = practice(assemble("HALT"))
        self.assertEqual((), empty.questions)
        self.assertEqual("empty", empty.grade([])["status"])
