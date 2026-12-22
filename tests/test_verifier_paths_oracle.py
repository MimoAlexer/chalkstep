"""Replay verifier counterexamples independently, allowing either JZ successor."""
from itertools import product
import unittest

import chalkstep as cs


def program(*rows, slots=("x", "x")):
    code = []
    for pc, row in enumerate(rows):
        op, arg = (row, None) if isinstance(row, str) else row
        code.append(cs.Instruction(op, arg, cs.Span(pc, pc + 1)))
    return cs.Program("." * len(rows), tuple(code), slots)


class VerifierPathTests(unittest.TestCase):
    def replay(self, p, path, target):
        pcs, heights = path.pcs, path.heights
        self.assertIs(type(pcs), tuple)
        self.assertIs(type(heights), tuple)
        self.assertTrue(pcs)
        self.assertEqual((pcs[0], pcs[-1]), (0, target))
        self.assertEqual(len(pcs), len(heights))
        height, live = 0, set()
        for i, pc in enumerate(pcs):
            self.assertIs(type(pc), int)
            self.assertIs(type(heights[i]), int)
            self.assertIn(pc, range(len(p.code)))
            self.assertEqual(heights[i], height)
            if i == len(pcs) - 1:
                return height, live  # The failing instruction has not run.
            op, arg = p.code[pc].op, p.code[pc].arg
            edges = (arg,) if op == "JUMP" else (pc + 1, arg) if op == "JZ" else (pc + 1,)
            self.assertIn(pcs[i + 1], edges)
            if op == "LOAD":
                self.assertIn(arg, live)
            if op in ("STORE", "INPUT"):
                live.add(arg)
            if op == "CLEAR":
                live.discard(arg)
            if op in ("PUSH", "LOAD"):
                height += 1
            elif op in ("STORE", "PRINT", "JZ"):
                height -= 1
            else:
                self.assertIn(op, ("JUMP", "INPUT", "CLEAR", "SITE"))
            self.assertIn(height, range(257))

    def reject(self, p, kind, pc, *, slot=None, incoming=None):
        with self.assertRaises(cs.VerificationError) as caught:
            cs.verify(p)
        error = caught.exception
        self.assertIsInstance(error, cs.ChalkError)
        self.assertEqual((error.phase, error.kind, error.pc, error.slot),
                         ("verify", kind, pc, slot))
        self.assertIs(type(error.paths), tuple)
        self.assertEqual(len(error.paths), 2 if kind == "merge" else 1)
        states = [self.replay(p, path, pc) for path in error.paths]
        if kind == "merge":
            self.assertNotEqual(states[0][0], states[1][0])
        else:
            self.assertEqual(states[0][0], incoming)
        if slot is not None:
            self.assertNotIn(slot, states[0][1])

    def test_join_and_backedge_to_entry(self):
        # An independent HALT exit leaves the inconsistent join as the sole fault.
        join = program(("PUSH", 1), ("JZ", 8), ("PUSH", 1), ("JZ", 6),
                       ("PUSH", 9), ("JUMP", 7), ("JUMP", 7), ("JUMP", 7), "HALT")
        self.reject(join, "merge", 7)
        loop = program(("PUSH", 0), ("JZ", 4), ("PUSH", 1), ("JUMP", 0), "HALT")
        self.reject(loop, "merge", 0)

    def test_operand_counts_and_stack_limits(self):
        self.reject(program("NEG", "HALT"), "underflow", 0, incoming=0)
        self.reject(program(("PUSH", 2), "ADD", "HALT"), "underflow", 1, incoming=1)
        self.reject(program(("PUSH", 1), "MARK", "PRINT", "HALT"), "nonempty", 1, incoming=1)
        self.reject(program(("PUSH", 1), "HALT"), "nonempty", 1, incoming=1)
        self.reject(program(*([("PUSH", 1)] * 257 + ["PRINT"] * 257 + ["HALT"])),
                    "overflow", 256, incoming=256)

    def test_unset_at_join(self):
        p = program(("PUSH", 1), ("JZ", 5), ("PUSH", 3), ("STORE", 1),
                    ("JUMP", 6), ("CLEAR", 1), ("LOAD", 1), "PRINT", "HALT")
        self.reject(p, "uninitialized", 6, slot=1, incoming=0)

    def test_unset_only_after_a_backedge(self):
        # Every first visit to LOAD is valid. Slots 0 and 255 share a name.
        clear = [("CLEAR", 255)]
        restore = [("PUSH", 3), ("STORE", 255)]
        arms = [([], True), ([("CLEAR", 0)], True), (clear + restore, True),
                (clear, False), (clear + [("PUSH", 1), ("STORE", 0)], False)]
        for (left, left_ok), (right, right_ok) in product(arms, repeat=2):
            with self.subTest(left=left, right=right):
                second = 8 + len(left)
                end = second + len(right) + 1
                p = program(("INPUT", 0), *restore, ("LOAD", 255), ("JZ", end),
                            ("PUSH", 1), ("JZ", second), *left, ("JUMP", 3),
                            *right, ("JUMP", 3), "HALT", slots=("x",) * 256)
                if left_ok and right_ok:
                    cs.verify(p)
                else:
                    self.reject(p, "uninitialized", 3, slot=255, incoming=0)

    def test_structural_failures(self):
        for row in ("UNKNOWN", ("PUSH", True), ("JUMP", 2)):
            with self.subTest(row=row), self.assertRaises(cs.ChalkError) as caught:
                cs.verify(program(row, "HALT"))
            self.assertEqual(caught.exception.phase, "verify")


if __name__ == "__main__":
    unittest.main()
