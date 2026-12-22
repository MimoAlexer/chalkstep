"""Adversarial frame metadata over independently valid instruction streams."""
from dataclasses import replace
import unittest

from chalkstep import ChalkError, Frame, Instruction, Machine, Program, Span, verify


CALL = Span(0, 1)


def frame(site, end):
    return Frame(site, end, CALL)


def plain(text):
    """Numeric PCs keep each edge explicit. First prove the unframed code."""
    code = []
    for row in text.split(";"):
        op, _, arg = row.strip().partition(" ")
        code.append(Instruction(op, int(arg) if arg else None, CALL))
    base = Program("f()", tuple(code), ())
    verify(base)
    return base


class FrameOracle(unittest.TestCase):
    def accept(self, base, frames, output):
        candidate = replace(base, frames=frames)
        verify(candidate)
        self.assertEqual(Machine(candidate, limit=4096).run().output, output)

    def reject(self, base, frames):
        with self.subTest(code=len(base.code), frames=frames):
            with self.assertRaises(ChalkError):
                verify(replace(base, frames=frames))

    def test_exact_metadata_types_and_bounds(self):
        base = plain("PUSH 4; SITE; PUSH 5; ADD; PRINT; HALT")
        good = frame(1, 3)
        self.accept(base, (good,), (9,))
        for bad in (None, [good], (None,), ((1, 3, CALL),)):
            self.reject(base, bad)
        for site in (True, 1.0, None, -1, 0, 2, 6):
            self.reject(base, (frame(site, 3),))
        for end in (False, 3.0, None, -1, 1, len(base.code), len(base.code) + 1):
            self.reject(base, (frame(1, end),))
        for call in (None, (0, 1), Span(False, 1), Span(0, True), Span(0, 1.0),
                     Span(-1, 1), Span(2, 1), Span(0, 4), Span(0, 0)):
            self.reject(base, (Frame(1, 3, call),))

    def test_all_sites_once_in_pc_order_or_no_metadata(self):
        self.accept(plain("PUSH 7; SITE; PRINT; HALT"), (), (7,))
        base = plain("SITE; PUSH 9; SITE; PUSH 4; SUB; PRINT; HALT")
        a, b = frame(0, 2), frame(2, 4)
        self.accept(base, (a, b), (5,))  # The end of a is the start of b.
        for bad in ((a,), (b,), (b, a), (a, a), (a, a, b), (a, b, b)):
            self.reject(base, bad)

    def test_nesting_depth_is_distinct_from_frame_count(self):
        for depth in (2, 96, 97):
            base = plain("SITE; " * depth + "PUSH 7; PRINT; HALT")
            # A chain of zero-argument tail calls returns at one shared PC.
            frames = tuple(frame(i, depth + 1) for i in range(depth))
            if depth <= 96:
                self.accept(base, frames, (7,))
            else:
                self.reject(base, frames)
        siblings = plain("SITE; PUSH 1; PRINT; " * 100 + "HALT")
        self.accept(siblings, tuple(frame(3*i, 3*i + 2) for i in range(100)), (1,) * 100)

    def test_intersecting_intervals_and_invalid_returns(self):
        # Each individual interval has the right return height and no bad
        # edges. Only their relationship makes the first pair impossible.
        base = plain("SITE; SITE; PUSH 5; NEG; PRINT; HALT")
        self.reject(base, (frame(0, 3), frame(1, 4)))
        self.accept(base, (frame(0, 4), frame(1, 3)), (-5,))
        body = plain("SITE; PUSH 1; PUSH 2; ADD; PRINT; HALT")
        self.reject(body, (frame(0, 3),))  # Two results.
        self.reject(body, (frame(0, 5),))  # No result.
        self.accept(body, (frame(0, 4),), (3,))

    def test_stack_prefix_is_untouched_even_temporarily(self):
        # A net +1 and a minimum boundary height >= entry are insufficient.
        # NEG and ADD each replace a caller value without dipping below it.
        for body in ("NEG; PUSH 8", "PUSH 2; ADD; PUSH 8", "JZ 3; PUSH 4; PUSH 8"):
            base = plain(f"PUSH 4; SITE; {body}; ADD; PRINT; HALT")
            self.reject(base, (frame(1, len(base.code) - 3),))
        nested = plain("SITE; PUSH 4; SITE; NEG; PUSH 8; ADD; PRINT; HALT")
        self.reject(nested, (frame(0, 6), frame(2, 5)))  # Only inner prefix at risk.

    def test_edges_are_checked_at_every_frame_boundary(self):
        # JZ skips the nested SITE. This edge is legal for the outer frame.
        bypass = plain("SITE; PUSH 0; JZ 4; SITE; PUSH 8; PRINT; HALT")
        self.reject(bypass, (frame(0, 5), frame(3, 5)))
        # A jump over a complete call and a jump directly to SITE are legal.
        skip = plain("PUSH 1; JZ 4; PUSH 9; JUMP 6; SITE; PUSH 7; PRINT; HALT")
        self.accept(skip, (frame(4, 6),), (9,))
        branch = plain("SITE; PUSH 8; PUSH 0; JZ 5; NEG; PRINT; HALT")
        self.reject(branch, (frame(0, 4),))  # Exits past the declared end.
        self.accept(branch, (frame(0, 5),), (8,))  # Jumps exactly to the end.

    def test_forward_only_body_and_forbidden_stops(self):
        for target in (0, 1):
            base = plain(f"SITE; PUSH 1; JZ {target}; PUSH 8; PRINT; HALT")
            self.reject(base, (frame(0, 4),))
        # The surrounding caller may loop back to SITE from outside the call.
        self.accept(plain("SITE; PUSH 1; JZ 0; HALT"), (frame(0, 2),), ())
        self.reject(plain("SITE; MARK; PUSH 1; PRINT; HALT"), (frame(0, 3),))
        other_halt = plain("SITE; PUSH 1; JZ 4; HALT; PUSH 8; PRINT; HALT")
        self.reject(other_halt, (frame(0, 5),))


if __name__ == "__main__":
    unittest.main()
