"""Compact, canonical binary wire format for verified Chalkstep programs."""
from __future__ import annotations

from typing import Callable, NoReturn

from .format import MAX_FILE, loads
from .model import MAX_CODE, MAX_SLOTS, MAX_SOURCE, ChalkError, Frame, Instruction, Program, Span
from .verify import Verification, verify
from .worklist import VerificationLog

MAGIC = b"\x89CSB\x01"
MAX_BINARY = 2 * 1024 * 1024
# Indices are public wire IDs. Never derive these from dict or set iteration.
WIRE_OPS = (
    "HALT", "MARK", "PUSH", "LOAD", "STORE", "CLEAR", "INPUT", "PRINT",
    "ASSERT", "JUMP", "JZ", "NEG", "NOT", "BOOL", "ADD", "SUB",
    "MUL", "DIV", "MOD", "EQ", "NE", "LT", "LE", "GT", "GE", "SITE",
)
_CODES = {op: index for index, op in enumerate(WIRE_OPS)}
_SLOTS = frozenset({"INPUT", "LOAD", "STORE", "CLEAR"})
_TARGETS = frozenset({"JUMP", "JZ"})


def _unsigned(out: bytearray, n: int) -> None:
    while n >= 128:
        out.append((n & 127) | 128)
        n >>= 7
    out.append(n)


def _text(out: bytearray, value: str) -> None:
    raw = value.encode("utf-8")
    _unsigned(out, len(raw))
    out.extend(raw)


def _span(out: bytearray, span: Span) -> None:
    _unsigned(out, span.start)
    _unsigned(out, span.end - span.start)


def pack(program: Program) -> bytes:
    """Verify and encode a program. No execution state is included."""
    verify(program)
    data = bytearray(MAGIC)
    _text(data, program.name)
    _text(data, program.source)
    _unsigned(data, len(program.slots))
    for name in program.slots:
        _text(data, name)
    _unsigned(data, len(program.code))
    for ins in program.code:
        data.append(_CODES[ins.op])
        if ins.op == "PUSH":
            value = ins.arg
            _unsigned(data, 2 * value if value >= 0 else -2 * value - 1)
        elif ins.op in _SLOTS or ins.op in _TARGETS:
            _unsigned(data, ins.arg)
        _span(data, ins.span)
    _unsigned(data, len(program.frames))
    for frame in program.frames:
        _unsigned(data, frame.site)
        _unsigned(data, frame.end)
        _span(data, frame.call)
    return bytes(data)


class _Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def error(self, message: str) -> NoReturn:
        raise ChalkError("verify", f"binary byte {self.pos}  {message}", Span(0, 0))

    def byte(self) -> int:
        if self.pos == len(self.data):
            self.error("truncated bytecode")
        value = self.data[self.pos]
        self.pos += 1
        return value

    def uint(self, maximum: int, field: str) -> int:
        value = 0
        for shift in range(0, 64, 7):
            octet = self.byte()
            if shift == 63 and octet > 1:
                self.error(f"{field} exceeds 64 bits")
            value |= (octet & 127) << shift
            if value > maximum:
                self.error(f"{field} out of range")
            if octet < 128:
                if shift and octet == 0:
                    self.error(f"noncanonical {field}")
                return value
        self.error(f"unterminated {field}")

    def text(self, maximum: int, field: str) -> str:
        size = self.uint(maximum * 4, field + " byte length")
        end = self.pos + size
        if end > len(self.data):
            self.error(f"truncated {field}")
        try:
            value = self.data[self.pos:end].decode("utf-8")
        except UnicodeDecodeError:
            self.error(f"invalid UTF-8 in {field}")
        self.pos = end
        if len(value) > maximum:
            self.error(f"{field} too long")
        return value

    def span(self, size: int) -> Span:
        start = self.uint(size, "span start")
        length = self.uint(size - start, "span length")
        return Span(start, start + length)

    def instruction(self, size: int) -> Instruction:
        code = self.byte()
        if code >= len(WIRE_OPS):
            self.error("unknown opcode")
        op = WIRE_OPS[code]
        arg = None
        if op == "PUSH":
            raw = self.uint((1 << 64) - 1, "literal")
            arg = (raw >> 1) ^ -(raw & 1)
        elif op in _SLOTS:
            arg = self.uint(MAX_SLOTS - 1, "slot")
        elif op in _TARGETS:
            arg = self.uint(MAX_CODE - 1, "target")
        return Instruction(op, arg, self.span(size))


def unpack(data: bytes, *, log: VerificationLog | None = None) -> Program:
    """Decode exactly one binary program and verify every instruction and frame."""
    return _decode(data, log=log)[0]


def _decode(data: bytes, mark: Callable[[str, int | None, int], None] | None = None,
            *, log: VerificationLog | None = None) -> tuple[Program, Verification]:
    """A single grammar for execution and inspection. Optionally stream record ends."""
    if type(data) is not bytes:
        raise TypeError("binary bytecode must be bytes")
    reader = _Reader(data)
    if len(data) > MAX_BINARY:
        reader.error("binary bytecode exceeds 2 MiB")
    if not data.startswith(MAGIC):
        reader.error("invalid binary header or version")
    reader.pos = len(MAGIC)
    if mark:
        mark("magic", None, reader.pos)
    name = reader.text(1024, "program name")
    if mark:
        mark("name", None, reader.pos)
    source = reader.text(MAX_SOURCE, "source")
    if mark:
        mark("source", None, reader.pos)
    count = reader.uint(MAX_SLOTS, "slot count")
    if mark:
        mark("slot_count", None, reader.pos)
    slots = []
    for index in range(count):
        slots.append(reader.text(64, "slot name"))
        if mark:
            mark("slot", index, reader.pos)
    count = reader.uint(MAX_CODE, "instruction count")
    if mark:
        mark("instruction_count", None, reader.pos)
    if count == 0 or 3 * count > len(data) - reader.pos:
        reader.error("invalid or truncated instruction table")
    code = []
    for pc in range(count):
        code.append(reader.instruction(len(source)))
        if mark:
            mark("instruction", pc, reader.pos)
    count = reader.uint(count, "frame count")
    if mark:
        mark("frame_count", None, reader.pos)
    if 4 * count > len(data) - reader.pos:
        reader.error("truncated frame table")
    frames = []
    for index in range(count):
        frames.append(Frame(reader.uint(MAX_CODE - 1, "frame site"),
                            reader.uint(MAX_CODE - 1, "frame end"), reader.span(len(source))))
        if mark:
            mark("frame", index, reader.pos)
    if reader.pos != len(data):
        reader.error("trailing bytes after program")
    program = Program(source, tuple(code), tuple(slots), name, tuple(frames))
    return program, verify(program, log=log)


def decode_program(data: bytes, *, log: VerificationLog | None = None) -> Program:
    """Recognize binary by its first byte. Otherwise require strict UTF-8 JSON."""
    if type(data) is not bytes:
        raise TypeError("bytecode input must be bytes")
    if data.startswith(MAGIC[:1]):
        return unpack(data, log=log)
    if len(data) > MAX_FILE:
        raise ChalkError("verify", "bytecode exceeds 4 MiB", Span(0, 0))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ChalkError("verify", "invalid UTF-8 bytecode", Span(0, 0)) from None
    return loads(text, log=log)
