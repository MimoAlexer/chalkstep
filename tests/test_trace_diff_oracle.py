"""Derive expected differences offline from two complete, independent traces."""

from dataclasses import asdict
import json
import unittest

import chalkstep as c


COUNTDOWN = """.slot n
INPUT 0
again:
LOAD 0
JZ done
LOAD 0
PUSH 1
SUB
STORE 0
JUMP again
done:
PUSH 2
PUSH 2
{}
PRINT
HALT
"""

BRANCH = """.slot n
INPUT 0
LOAD 0
JZ {}
LOAD 0
JZ both
zero:
MARK
both:
HALT
"""

EFFECTS = ("before", "after", "write", "printed", "next_pc")
IDENTITY = ("pc", "op", "arg")


def recording(program, inputs):
    vm = c.Machine(program, inputs=inputs, limit=200)
    return [json.loads(json.dumps(asdict(event))) for event in vm.trace()]


def programs():
    for n, context in ((0, 0), (1, 2), (4, 5)):
        left = c.assemble(COUNTDOWN.format("ADD"), "left")
        for op in ("MUL", "SUB"):
            # 2+2 == 2*2, yet the instructions differ at step 7*n + 6.
            right = c.assemble("// π\n" + COUNTDOWN.format(op), "right")
            yield left, right, {"n": n}, context

    for n in (0, 2**63-1):
        # Different jump targets. Only a taken branch changes next_pc.
        yield c.assemble(BRANCH.format("zero")), c.assemble(BRANCH.format("both")), {"n": n}, 3

    prefix = ".slot n\nINPUT 0\nLOAD 0\n"
    for first, second in (("STORE 0", "ASSERT"), ("PRINT", "ASSERT"), ("STORE 0", "PRINT")):
        # STORE writes the very same value. It is still a recorded write.
        yield (c.assemble(prefix + first + "\nHALT"),
               c.assemble(prefix + second + "\nHALT"), {"n": 2**63-1}, 3)

    yield c.assemble("HALT"), c.assemble("MARK\nHALT"), {}, 3
    yield c.assemble("PUSH 1\nPRINT\nHALT", "a"), c.assemble(
        "// 📝\n  PUSH 1\n\nPRINT  // same effect\nHALT\n", "b"), {}, 1


class TraceDiffOracle(unittest.TestCase):
    def test_first_difference_and_ordered_context(self):
        for left, right, inputs, size in programs():
            a = recording(left, inputs)
            b = recording(right, inputs)
            pairs = list(zip(a, b))
            for strict in (False, True):
                with self.subTest(left=left.source, right=right.source,
                                  inputs=inputs, instructions=strict):
                    keys = EFFECTS + (IDENTITY if strict else ())
                    differences = [[k for k in keys if l[k] != r[k]] for l, r in pairs]
                    first = next((i for i, fields in enumerate(differences) if fields), None)
                    report = c.trace_diff(left, right, inputs=inputs,
                                          context=size, instructions=strict)
                    if first is None:
                        self.assertEqual(len(a), len(b))
                        self.assertEqual(("agree", "halt", len(a)),
                                         (report["status"], report["termination"],
                                          report["matched"]))
                    else:
                        self.assertEqual(("different", first + 1, first),
                                         (report["status"], report["step"], report["matched"]))
                        self.assertCountEqual(differences[first], report["fields"])
                        current = report["current"]
                        self.assertEqual(pairs[first], (current["left"], current["right"]))
                        context = [(pair["left"], pair["right"]) for pair in report["context"]]
                        self.assertEqual(pairs[max(0, first - size):first], context)

    def test_fault_is_not_a_commit(self):
        text = "PUSH 7\nPUSH 0\nDIV\nPRINT\nHALT"
        bad = c.assemble(text)
        same = c.assemble("// different location\n" + text)
        good = c.assemble(text.replace("DIV", "ADD"))
        report = c.trace_diff(bad, same)
        self.assertEqual(("agree", "fault", 2),
                         (report["status"], report["termination"], report["matched"]))
        for left, right in ((bad, good), (good, bad)):
            report = c.trace_diff(left, right)
            self.assertEqual(("different", 3, 2),
                             (report["status"], report["step"], report["matched"]))
        self.assertEqual("inconclusive", c.trace_diff(bad, good, limit=2)["status"])

    def test_limit_on_just_one_side(self):
        prefix = "PUSH 1\nPRINT\nPUSH 2\n"
        printing = c.assemble(prefix + "PRINT\nHALT")
        checking = c.assemble(prefix + "ASSERT\nHALT")
        for left, right in ((printing, checking), (checking, printing)):
            report = c.trace_diff(left, right, output_limit=1)
            self.assertEqual("inconclusive", report["status"])
