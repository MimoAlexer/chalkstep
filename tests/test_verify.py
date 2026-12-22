"""Hand-built programs isolate the verifier from parser and compiler behavior."""

from dataclasses import replace
from itertools import product
import unittest

from chalkstep.model import (
    KEYWORDS, MAX_CODE, MAX_INT, MAX_SLOTS, MAX_SOURCE, MIN_INT,
    ChalkError, Instruction, Program, Span,
)
from chalkstep.verify import verify


SITE = Span(1, 2)
HALT = Instruction("HALT", None, Span(2, 2))


def op(name, arg=None):
    return Instruction(name, arg, SITE)


def program(*code, slots=("x", "x")):
    return Program("ab", code, slots)


class VerifierTests(unittest.TestCase):
    def rejected(self, candidate, reason, span=None):
        with self.assertRaises(ChalkError) as caught:
            verify(candidate)
        err = caught.exception
        self.assertEqual(err.phase, "verify")
        self.assertIn(reason, err.message)
        if span is not None:
            self.assertEqual(err.span, span)

    def test_branch_proof(self):
        candidate = program(
            op("MARK"), op("PUSH", 0), op("JZ", 6),
            op("PUSH", 8), op("STORE", 1), op("JUMP", 8),
            op("PUSH", 3), op("STORE", 1),
            op("LOAD", 1), op("PUSH", 2), op("MUL"), op("PRINT"), HALT,
        )
        proof = verify(candidate)
        self.assertEqual(proof.max_stack, 2)
        self.assertEqual(proof.heights, (0, 0, 1, 0, 1, 0, 0, 1, 0, 1, 2, 1, 0))
        self.assertEqual(proof.initialized, (0, 0, 0, 0, 0, 2, 0, 0, 2, 2, 2, 2, 2))
        self.assertEqual(proof.successors[2], (3, 6))
        self.assertEqual(proof.successors[5], (8,))
        self.assertEqual(proof.successors[8], (9,))
        self.assertEqual(proof.successors[12], ())
        # Same name, different slot. Only the second is initialized.
        self.rejected(replace(candidate, code=candidate.code[:8] + (op("LOAD", 0),)
                              + candidate.code[9:]), "uninitialized", SITE)

    def test_backedge_loses_an_initialization(self):
        # The first visit looks safe. The second reaches LOAD via CLEAR.
        broken = program(
            op("PUSH", 1), op("STORE", 0),
            op("MARK"), op("LOAD", 0), op("JZ", 7),
            op("CLEAR", 0), op("JUMP", 2), HALT,
        )
        self.rejected(broken, "pc 3: LOAD of possibly uninitialized slot 0", SITE)

    def test_fixed_point_against_concrete_paths(self):
        # Compare intersection at each PC with enumeration of whole slot
        # states. All branches are nondeterministic in both analyses.
        choices = (("CLEAR", 0), ("CLEAR", 1), ("STORE", 0), ("STORE", 1))

        def change(action):
            operation, slot = action
            prefix = op("PUSH", 1) if operation == "STORE" else op("MARK")
            return prefix, op(operation, slot)

        for initial, left, right in product(choices, repeat=3):
            candidate = program(
                *change(initial), op("PUSH", 1), op("JZ", 7),
                *change(left), op("JUMP", 9), *change(right),
                op("PUSH", 1), op("JZ", 2), HALT,
            )
            # Enumerate possible concrete states without calling verify().
            seen = [set() for _ in candidate.code]
            todo = [(0, frozenset())]
            while todo:
                pc, slots = todo.pop()
                if slots in seen[pc]:
                    continue
                seen[pc].add(slots)
                inst = candidate.code[pc]
                if inst.op == "CLEAR":
                    slots = slots - {inst.arg}
                elif inst.op == "STORE":
                    slots = slots | {inst.arg}
                if inst.op in ("JUMP", "JZ"):
                    todo.append((inst.arg, slots))
                if inst.op not in ("JUMP", "HALT"):
                    todo.append((pc + 1, slots))
            expected = tuple(
                sum(1 << i for i in frozenset.intersection(*states)) for states in seen
            )
            self.assertEqual(verify(candidate).initialized, expected, candidate)

    def test_underflow_and_operand_counts(self):
        for name in "NEG NOT BOOL PRINT ASSERT".split():
            self.rejected(program(op(name), HALT), "underflow", SITE)
        for name in "ADD SUB MUL DIV MOD EQ NE LT LE GT GE".split():
            self.rejected(program(op("PUSH", 1), op(name), HALT), "underflow", SITE)
        for inst in (op("JZ", 1), op("STORE", 0)):
            self.rejected(program(inst, HALT), "underflow", SITE)
        self.rejected(program(op("PUSH", 1), HALT), "empty stack", HALT.span)
        self.rejected(program(op("PUSH", 1), op("MARK"), op("PRINT"), HALT),
                      "empty stack", SITE)

    def test_control_flow(self):
        self.rejected(program(op("JUMP", 0)), "no HALT")
        self.rejected(program(op("MARK")), "falls off", SITE)
        self.rejected(program(HALT, op("JZ", 0)), "falls off", SITE)
        self.rejected(program(op("JUMP", 2), op("MARK"), HALT), "unreachable", SITE)
        self.rejected(program(op("PUSH", 1), op("JZ", 3), op("PUSH", 1),
                              op("JUMP", 4), HALT), "inconsistent stack height", SITE)
        self.rejected(program(op("PUSH", 1), op("PUSH", 1), op("JZ", 0),
                              op("PRINT"), HALT), "inconsistent stack height", SITE)
        self.assertEqual(verify(program(op("PUSH", 1), op("JZ", 2), HALT)).successors[1],
                         (2,))

    def test_operand_and_record_types(self):
        for bad in (None, [], 0, object()):
            self.rejected(bad, "Program")
            self.rejected(program(bad), "Instruction")
            self.rejected(program(op(bad), HALT), "opcode", SITE)
        self.rejected(program(HALT, op("NATIVE")), "opcode", SITE)
        for arg in (True, False, None, 0.0, "1", [], -1, 2):
            for name in ("JZ", "JUMP"):
                self.rejected(program(op(name, arg), HALT), "jump target", SITE)
            for name in ("LOAD", "STORE", "CLEAR"):
                self.rejected(program(op(name, arg), HALT), "slot index", SITE)
        for arg in (True, False, None, 0.0, "1", [], MIN_INT - 1, MAX_INT + 1):
            self.rejected(program(op("PUSH", arg), HALT), "64-bit", SITE)
        for arg in (0, False, "", []):
            self.rejected(program(op("HALT", arg)), "no operand", SITE)
        for value in (MIN_INT, MAX_INT):
            verify(program(op("PUSH", value), op("PRINT"), HALT))

    def test_source_and_span_integrity(self):
        for bad in (None, (0, 1), Span(-1, 1), Span(1, 0), Span(1, 3),
                    Span(False, 1), Span(0, 1.0)):
            self.rejected(program(replace(HALT, span=bad)), "span", Span(0, 0))
        for bad in (None, "a" * (MAX_SOURCE + 1), "a\udfff"):
            self.rejected(replace(program(HALT), source=bad), "source")
        for bad in (None, "a" * 1025, "a\n", "\x7f", "\x85", "\ud800"):
            self.rejected(replace(program(HALT), name=bad), "program name")
        verify(replace(program(HALT), source="🦉" * MAX_SOURCE, name="Ø" * 1024))

    def test_structure_limits(self):
        for bad in ([], (), [HALT], (HALT,) * (MAX_CODE + 1)):
            self.rejected(replace(program(HALT), code=bad), "instructions")
        for bad in ([], ("x",) * (MAX_SLOTS + 1)):
            self.rejected(program(HALT, slots=bad), "slot names")
        for bad in (True, [], "", "ü", "1x", "a b", "x\n", "x" * 65, *KEYWORDS):
            self.rejected(program(HALT, slots=(bad,)), "identifier")
        candidate = program(
            op("PUSH", 5), op("STORE", 255), HALT, slots=("_" + "a" * 63,) * MAX_SLOTS,
        )
        self.assertEqual(verify(candidate).initialized[-1], 1 << 255)
        # The largest legal straight-line program must not recurse.
        full = replace(program(HALT), code=(op("MARK"),) * (MAX_CODE - 1) + (HALT,))
        self.assertEqual(verify(full).max_stack, 0)


if __name__ == "__main__":
    unittest.main()
