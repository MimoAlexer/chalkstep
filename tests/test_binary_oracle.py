"""Independent CSB/1 wire vectors and structural rejection cases."""

import unittest

from chalkstep import (
    ChalkError, Frame, Instruction, Program, Span, compile_source, dumps, verify,
)


MAGIC = b"\x89CSB\x01"
OPS = ("HALT MARK PUSH LOAD STORE CLEAR INPUT PRINT ASSERT JUMP JZ NEG NOT BOOL "
       "ADD SUB MUL DIV MOD EQ NE LT LE GT GE SITE").split()
EMPTY = bytes.fromhex("89 43 53 42 01 01 78 00 00 01 00 00 00 00")
UNICODE = bytes.fromhex(
    "89 43 53 42 01  02 ce bb  07 cf 80 f0 9f 99 82 78  01 01 78  07 "
    "06 00 02 01  19 00 01  03 00 02 01  02 81 01 01 01  0e 00 02 "
    "07 00 03  00 03 00  01 01 05 02 01"
)
PUSH = MAGIC + bytes.fromhex("00 00 00 03 02")
TAIL = bytes.fromhex("00 00  07 00 00  00 00 00  00")


def vectors():
    point = Span(0, 0)
    halt = Instruction("HALT", None, point)
    yield Program("", (halt,), (), "x"), EMPTY
    # Two bytes for λ and seven for π🙂x. The final x is at character 2.
    yield Program("π🙂x", (
        Instruction("INPUT", 0, Span(2, 3)),
        Instruction("SITE", None, Span(0, 1)),
        Instruction("LOAD", 0, Span(2, 3)),
        Instruction("PUSH", -65, Span(1, 2)),
        Instruction("ADD", None, Span(0, 2)),
        Instruction("PRINT", None, Span(0, 3)),
        Instruction("HALT", None, Span(3, 3)),
    ), ("x",), "λ", (Frame(1, 5, Span(2, 3)),)), UNICODE
    for integer, encoded in (
        (0, "00"), (-1, "01"), (1, "02"), (63, "7e"), (-64, "7f"),
        (64, "80 01"), (-65, "81 01"), (8191, "fe 7f"), (-8192, "ff 7f"),
        (8192, "80 80 01"), (-8193, "81 80 01"),
        (2**63-1, "fe ff ff ff ff ff ff ff ff 01"),
        (-(2**63), "ff ff ff ff ff ff ff ff ff 01"),
    ):
        code = (Instruction("PUSH", integer, point), Instruction("PRINT", None, point), halt)
        yield Program("", code, (), ""), PUSH + bytes.fromhex(encoded) + TAIL


def unsigned(n):
    high, low = divmod(n, 128)
    return bytes([128 + low]) + unsigned(high) if high else bytes([low])


def text_field(value):
    encoded = value.encode("utf-8")
    return unsigned(len(encoded)) + encoded


def span_bytes(span):
    return unsigned(span.start) + unsigned(span.end - span.start)


def reference_wire(p):
    parts = [MAGIC, text_field(p.name), text_field(p.source), unsigned(len(p.slots))]
    parts.extend(map(text_field, p.slots))
    parts.append(unsigned(len(p.code)))
    for ins in p.code:
        parts.append(bytes([OPS.index(ins.op)]))
        if ins.op == "PUSH":
            parts.append(unsigned(2 * abs(ins.arg) - int(ins.arg < 0)))
        elif ins.op in ("LOAD", "STORE", "CLEAR", "INPUT", "JUMP", "JZ"):
            parts.append(unsigned(ins.arg))
        parts.append(span_bytes(ins.span))
    parts.append(unsigned(len(p.frames)))
    for f in p.frames:
        parts.extend((unsigned(f.site), unsigned(f.end), span_bytes(f.call)))
    return b"".join(parts)


def all_opcodes():
    # Exercise two-byte slot indices and both wide jump targets. The JZ's
    # taken path reaches SITE. Its fallthrough takes JUMP over that SITE.
    rows = [("INPUT", 128), ("LOAD", 128), ("JZ", 130)] + [("MARK", None)] * 126
    rows += [("JUMP", 131), ("SITE", None), ("PUSH", 1), ("STORE", 128),
             ("LOAD", 128), ("CLEAR", 128), ("NEG", None), ("BOOL", None),
             ("NOT", None), ("NOT", None), ("ASSERT", None)]
    for op in OPS[14:25]:
        rows.extend((("PUSH", 8), ("PUSH", 2), (op, None), ("PRINT", None)))
    rows.append(("HALT", None))
    code = tuple(Instruction(op, arg, Span(128 if i % 2 else 0, 129))
                 for i, (op, arg) in enumerate(rows))
    return Program("λ"*128 + "z", code, tuple(f"s{i}" for i in range(129)), "é"*64)


def malformed():
    for stop in range(len(UNICODE)):
        yield UNICODE[:stop]
    yield EMPTY + b"\x00"                             # trailing data
    yield MAGIC[:-1] + b"\x02" + EMPTY[5:]           # unknown version
    yield MAGIC + b"\x81\x00" + EMPTY[6:]            # non-minimal name length
    yield EMPTY[:6] + b"\xff" + EMPTY[7:]             # invalid UTF-8
    yield PUSH + b"\x80\x00" + TAIL                  # non-minimal zero
    yield PUSH + b"\x80"*9 + b"\x02" + TAIL         # ZigZag >= 2**64
    yield EMPTY[:10] + b"\x1a" + EMPTY[11:]           # unknown opcode
    yield EMPTY[:11] + b"\x01" + EMPTY[12:]           # span outside empty source
    yield UNICODE[:-4] + b"\x02" + UNICODE[-3:]       # frame starts at LOAD
    yield UNICODE[:-2] + b"\x04\x01"                 # call outside source
    yield EMPTY[:9] + bytes.fromhex("02 07 00 00  00 00 00  00")  # PRINT underflow


class BinaryOracle(unittest.TestCase):
    def test_fixed_vectors_and_reference_encoder_agree(self):
        for program, fixed in vectors():
            verify(program)
            self.assertEqual(fixed, reference_wire(program))
        wide = all_opcodes()
        verify(wide)
        self.assertEqual(set(OPS), {instr.op for instr in wide.code})

    def test_canonical_bytes_and_dual_format_reader(self):
        from chalkstep import decode_program, pack, unpack

        inline = compile_source("fn a(x)=x+1; fn b(x)=a(a(x)); print b(7);")
        self.assertEqual(3, len(inline.frames))
        pairs = list(vectors()) + [(p, reference_wire(p)) for p in (all_opcodes(), inline)]
        for program, fixed in pairs:
            with self.subTest(vector=fixed[:30]):
                encoded = pack(program)
                self.assertIs(type(encoded), bytes)
                self.assertEqual(fixed, encoded)
                self.assertEqual(program, unpack(fixed))
                self.assertEqual(program, decode_program(fixed))
                json_bytes = dumps(program).encode("utf-8")
                self.assertEqual(program, decode_program(json_bytes))
                with self.assertRaises(ChalkError) as caught:
                    unpack(json_bytes)
                self.assertEqual("verify", caught.exception.phase)

    def test_strict_reader_and_structural_verification(self):
        from chalkstep import decode_program, pack, unpack

        for blob in malformed():
            for reader in (unpack, decode_program):
                with self.subTest(reader=reader.__name__, data=blob):
                    with self.assertRaises(ChalkError) as caught:
                        reader(blob)
                    self.assertEqual("verify", caught.exception.phase)
        bad = Program("", (Instruction("PRINT", None, Span(0, 0)),
                           Instruction("HALT", None, Span(0, 0))), (), "x")
        with self.assertRaises(ChalkError) as caught:
            pack(bad)
        self.assertEqual("verify", caught.exception.phase)
