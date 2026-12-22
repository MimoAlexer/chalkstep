"""Stable, data-only bytecode interchange and annotated listings."""
from __future__ import annotations

import json
from typing import NoReturn

from .model import (
    MAX_CODE, MAX_SLOTS, ChalkError, Frame, Instruction, Program, SourceMap, Span,
)
from .verify import Verification, verify
from .worklist import VerificationLog

MAX_FILE = 4 * 1024 * 1024
FORMAT = "chalkstep/1"
INPUT_FORMAT = "chalkstep/2"
SITE_FORMAT = "chalkstep/3"
FRAME_FORMAT = "chalkstep/4"


def dumps(program: Program) -> str:
    """Serialize verified bytecode deterministically as compact ASCII JSON."""
    verify(program)
    data = {
        "format": (SITE_FORMAT if any(i.op == "SITE" for i in program.code)
                   else INPUT_FORMAT if program.inputs else FORMAT),
        "name": program.name,
        "source": program.source,
        "slots": program.slots,
        "code": [[i.op, i.arg, i.span.start, i.span.end] for i in program.code],
    }
    if program.frames:
        data["format"] = FRAME_FORMAT
        data["frames"] = [[f.site, f.end, f.call.start, f.call.end - f.call.start]
                          for f in program.frames]
    return json.dumps(data, separators=(",", ":"), ensure_ascii=True) + "\n"


def _invalid(message: str) -> NoReturn:
    raise ChalkError("verify", message, Span(0, 0))


def _record(pairs: list[tuple]) -> dict:
    record = dict(pairs)
    if len(record) != len(pairs):
        _invalid("duplicate JSON field")
    return record


def _integer(token: str) -> int:
    if len(token) > 20:
        _invalid("oversized JSON integer")
    return int(token)


def _non_integer(token: str) -> NoReturn:
    _invalid("only integers are accepted as JSON numbers")


def strict_json(text: str, label: str) -> object:
    """Shared strict JSON grammar for bytecode, replay sessions, suites and courses."""
    phase = {"suite": "suite", "session": "restore", "course": "course"}.get(label, "verify")
    try:
        return json.loads(text, object_pairs_hook=_record, parse_int=_integer,
                          parse_float=_non_integer, parse_constant=_non_integer)
    except ChalkError as exc:
        raise ChalkError(phase, exc.message, exc.span) from None
    except (ValueError, RecursionError):
        raise ChalkError(phase, f"invalid {label} JSON", Span(0, 0)) from None


def loads(text: str, *, log: VerificationLog | None = None) -> Program:
    """Reject malformed structure or invalid control flow before returning code."""
    if type(text) is not str:
        raise TypeError("bytecode text must be a string")
    if len(text) > MAX_FILE or len(text.encode("utf-8", "surrogatepass")) > MAX_FILE:
        _invalid("bytecode exceeds 4 MiB")
    data = strict_json(text, "bytecode")
    fields = {"format", "name", "source", "slots", "code"}
    if type(data) is dict and data.get("format") == FRAME_FORMAT:
        fields.add("frames")
    if (type(data) is not dict or set(data) != fields
            or data["format"] not in (FORMAT, INPUT_FORMAT, SITE_FORMAT, FRAME_FORMAT)):
        _invalid("expected a Chalkstep record with fields matching its format")
    frames = []
    if data["format"] == FRAME_FORMAT:
        table = data["frames"]
        if type(table) is not list or not 1 <= len(table) <= MAX_CODE:
            _invalid("expected a nonempty function frame array")
        for row in table:
            if type(row) is not list or len(row) != 4 or any(type(x) is not int for x in row):
                _invalid("expected [site, end, call offset, name length]")
            site, end, start, length = row
            frames.append(Frame(site, end, Span(start, start + length)))
    rows, slots = data["code"], data["slots"]
    if type(slots) is not list or len(slots) > MAX_SLOTS:
        _invalid("invalid slot table")
    if type(rows) is not list or len(rows) > MAX_CODE:
        _invalid("invalid code array")
    code = []
    for pc, row in enumerate(rows):
        if type(row) is not list or len(row) != 4:
            _invalid(f"pc {pc}: expected [op, arg, start, end]")
        op, arg, start, end = row
        if op == "SITE" and data["format"] not in (SITE_FORMAT, FRAME_FORMAT):
            _invalid(f"pc {pc}: SITE requires {SITE_FORMAT}")
        if op == "INPUT" and data["format"] == FORMAT:
            _invalid(f"pc {pc}: INPUT requires {INPUT_FORMAT}")
        code.append(Instruction(op, arg, Span(start, end)))
    program = Program(data["source"], tuple(code), tuple(slots), data["name"], tuple(frames))
    verify(program, log=log)
    return program


LISTING_HEADER = "   pc  source       in  instruction             successors"


def instruction_row(program: Program, proof: Verification, mapping: SourceMap, pc: int) -> str:
    """Render a verified instruction without scanning the rest of the program."""
    ins = program.code[pc]
    line, column = mapping.location(ins.span.start)
    label = f"{line}:{column}"
    text = ins.op
    if ins.arg is not None:
        text += f" {ins.arg}"
    targets = ", ".join(map(str, proof.successors[pc])) or "-"
    if ins.op in ("LOAD", "STORE", "CLEAR", "INPUT"):
        targets += f"   ({program.slots[ins.arg]})"
    return f"{pc:5}  {label:11} {proof.heights[pc]:3}  {text:22}  {targets}"


def disassemble(program: Program) -> str:
    """Show pre-instruction stack heights, source positions and control-flow edges."""
    proof = verify(program)
    mapping = SourceMap(program.source)
    lines = [f"{len(program.code)} instructions, {len(program.slots)} slots, "
             f"max stack {proof.max_stack}",
             LISTING_HEADER]
    for pc in range(len(program.code)):
        lines.append(instruction_row(program, proof, mapping, pc))
    return "\n".join(lines)
