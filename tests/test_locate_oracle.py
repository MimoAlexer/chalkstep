"""Check reverse source lookup by scanning every instruction for every offset."""

import unittest
from chalkstep import (
    ChalkError, Frame, Instruction, Machine, Program, Span, assemble,
    compile_source, verify,
)


def anchors():
    return Program("π🙂\nZ", (
        Instruction("MARK", None, Span(0, 2)),
        Instruction("PUSH", 10, Span(1, 1)),
        Instruction("PUSH", -3, Span(1, 2)),
        Instruction("ADD", None, Span(0, 3)),
        Instruction("PRINT", None, Span(2, 2)),
        Instruction("HALT", None, Span(4, 4)),
    ), ())


def programs():
    yield anchors()
    yield Program("x", (
        Instruction("SITE", None, Span(0, 1)),
        Instruction("PUSH", 3, Span(0, 1)),
        Instruction("PRINT", None, Span(0, 1)),
        Instruction("HALT", None, Span(1, 1)),
    ), (), frames=(Frame(0, 2, Span(0, 1)),))
    yield compile_source("")
    yield compile_source("// e\u0301🙂\r\nprint 2 +\n3;\r\n\n")
    yield compile_source("fn a(x)=x+1;\nfn b(x)=a(a(x));\nprint 7+b(1); print b(3);")
    calls = "fn a()=1; fn b()=a(); print 7+b(); print 0 && b();"
    for flag in (False, True):
        yield compile_source(calls, optimize=flag)
    yield assemble(".slot n\nINPUT 0\nMARK\nLOAD 0\nJZ none\nSITE\nPUSH 8 // π\n"
                   "JUMP done\nnone:\nPUSH 2\ndone:\nPRINT\nHALT\n")


def positions(source):
    line = column = 1
    for offset, character in enumerate(source):
        yield line, column, offset
        if character == "\n":
            line, column = line + 1, 1
        else:
            column += 1
    yield line, column, len(source)


def active_site(program, pc):
    return max((f.site for f in program.frames if f.site <= pc < f.end), default=None)


def scan(program, heights, offset):
    def matches(span):
        return span.start <= offset < span.end or span.start == span.end == offset

    instructions, markers = [], []
    for pc, ins in enumerate(program.code):
        if matches(ins.span):
            row = (pc, ins.op, ins.arg, ins.span, heights[pc], active_site(program, pc))
            group = markers if ins.op in ("MARK", "SITE") else instructions
            group.append(row)
    calls = tuple(sorted(f.site for f in program.frames if matches(f.call)))
    return tuple(instructions), tuple(markers), calls


class LocateOracle(unittest.TestCase):
    def test_hand_checked_offsets_and_dynamic_frames(self):
        program = anchors()
        heights = (0, 0, 1, 2, 1, 0)
        expected = (
            (1, 1, (3,), (0,)), (1, 2, (1, 2, 3), (0,)), (1, 3, (3, 4), ()),
            (2, 1, (), ()), (2, 2, (5,), ()),
        )
        for line, col, offset in positions(program.source):
            rows, marks, _ = scan(program, heights, offset)
            self.assertEqual(expected[offset], (line, col, tuple(r[0] for r in rows),
                                                tuple(r[0] for r in marks)))
        for program in programs():
            heights = verify(program).heights
            for flag in ((0, 1) if program.inputs else (0,)):
                vm = Machine(program, inputs={k: flag for k in program.inputs})
                while not vm.halted:
                    site = vm.frames[-1].site if vm.frames else None
                    self.assertEqual(site, active_site(program, vm.pc))
                    self.assertEqual(len(vm.stack), heights[vm.pc])
                    vm.step()

    def test_every_code_point_and_eof(self):
        from chalkstep import AddressMap, locate

        def details(rows):
            self.assertIs(type(rows), tuple)
            return tuple((r.pc, r.op, r.arg, r.span, r.height, r.frame) for r in rows)

        for program in programs():
            index = AddressMap(program)
            heights = verify(program).heights
            for line, col, offset in positions(program.source):
                with self.subTest(source=program.source, line=line, col=col):
                    hit = index.locate(line, col)
                    self.assertEqual(hit, locate(program, line, col))
                    self.assertEqual((line, col, offset), (hit.line, hit.column, hit.offset))
                    actual = details(hit.instructions), details(hit.markers), hit.calls
                    self.assertEqual(scan(program, heights, offset), actual)

    def test_coordinate_errors_and_immutability(self):
        from chalkstep import AddressMap, locate

        program = compile_source("print 2;\n\n")
        index = AddressMap(program)
        for query in (index.locate, lambda line, col: locate(program, line, col)):
            for bad in (0, -1, None, True, "1", 1.0):
                with self.assertRaises(ValueError):
                    query(bad, 1)
                with self.assertRaises(ValueError):
                    query(1, bad)
            for point in ((1, 10), (2, 2), (3, 2), (4, 1)):
                with self.assertRaises(ChalkError):
                    query(*point)
            hit = query(1, 1)
            with self.assertRaises((AttributeError, TypeError)):
                hit.offset = 9
            with self.assertRaises((AttributeError, TypeError)):
                hit.instructions[0].pc = 9
