"""A two-pass, label-based assembler for learning the verified stack machine."""
from __future__ import annotations

import re

from .model import (
    KEYWORDS, MAX_CODE, MAX_INT, MAX_SLOTS, MAX_SOURCE, MIN_INT, ChalkError,
    Instruction, Program, Span,
)
from .verify import OPCODES, verify
from .worklist import VerificationLog

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
_SLOT_OPS = frozenset({"LOAD", "STORE", "CLEAR", "INPUT"})
_BRANCHES = frozenset({"JUMP", "JZ"})


def _number(text: str, span: Span) -> int:
    if not re.fullmatch(r"[+-]?[0-9]{1,19}", text):
        raise ChalkError("assemble", "expected a signed decimal operand", span)
    value = int(text)
    if not MIN_INT <= value <= MAX_INT:
        raise ChalkError("assemble", "operand outside signed 64-bit range", span)
    return value


def assemble(source: str, name: str = "<assembly>", *,
             log: VerificationLog | None = None) -> Program:
    """Resolve labels to absolute PCs, then enforce all ordinary VM checks."""
    if type(source) is not str:
        raise TypeError("assembly must be a string")
    if len(source) > MAX_SOURCE:
        raise ChalkError("limit", "assembly exceeds the source limit",
                         Span(MAX_SOURCE, MAX_SOURCE + 1))
    slots: list[str] = []
    code: list[Instruction] = []
    labels: dict[str, tuple[int, Span]] = {}
    pending: list[tuple[int, str, Span]] = []
    pos = 0
    for line in source.split("\n"):
        raw = line.split("//", 1)[0]
        text = raw.strip(" \r\t")
        start = pos + len(raw) - len(raw.lstrip(" \r\t"))
        pos += len(line) + 1
        if not text:
            continue
        span = Span(start, start + len(text))
        if text.endswith(":"):
            label = text[:-1]
            if not _IDENTIFIER.fullmatch(label):
                raise ChalkError("assemble", "expected a single label followed by ':'", span)
            if label in labels:
                raise ChalkError("assemble", f"duplicate label '{label}'", span)
            labels[label] = len(code), span
            continue

        tokens = list(re.finditer(r"[^ \t\r]+", text))
        op = tokens[0].group()
        op_span = Span(start, start + len(op))
        if op != ".slot" and op not in OPCODES:
            raise ChalkError("assemble", "unknown opcode or directive", op_span)
        needs_arg = op == ".slot" or op == "PUSH" or op in _SLOT_OPS or op in _BRANCHES
        if len(tokens) != (2 if needs_arg else 1):
            message = "expects one operand" if needs_arg else "takes no operands"
            raise ChalkError("assemble", f"{op} {message}", span)

        arg = None
        if needs_arg:
            token = tokens[1].group()
            operand = Span(start + tokens[1].start(), span.end)
            if op == ".slot":
                if code or labels:
                    raise ChalkError("assemble", "slot declarations must come first", op_span)
                if not _IDENTIFIER.fullmatch(token) or token in KEYWORDS:
                    raise ChalkError("assemble", "invalid slot name", operand)
                if len(slots) >= MAX_SLOTS:
                    raise ChalkError("limit", f"more than {MAX_SLOTS} slots", operand)
                slots.append(token)
                continue
            if op in _BRANCHES:
                if not _IDENTIFIER.fullmatch(token):
                    raise ChalkError("assemble", f"{op} expects a label", operand)
                pending.append((len(code), token, operand))
            else:
                arg = _number(token, operand)
                if op in _SLOT_OPS and not 0 <= arg < len(slots):
                    raise ChalkError("assemble", "slot index out of bounds", operand)
        if len(code) >= MAX_CODE:
            raise ChalkError("limit", "too many instructions", span)
        code.append(Instruction(op, arg, span))

    for label, (target, span) in labels.items():
        if target == len(code):
            raise ChalkError("assemble", f"label '{label}' needs a following instruction", span)
    for pc, label, operand in pending:
        if label not in labels:
            raise ChalkError("assemble", f"undefined label '{label}'", operand)
        branch = code[pc]
        code[pc] = Instruction(branch.op, labels[label][0], branch.span)

    program = Program(source, tuple(code), tuple(slots), name)
    verify(program, log=log)
    return program


def to_assembly(program: Program) -> str:
    """Emit canonical, editable assembly. Reassembly intentionally remaps source sites."""
    verify(program)
    labels = {ins.arg for ins in program.code if ins.op in _BRANCHES}
    lines = [f".slot {name}" for name in program.slots]
    for pc, ins in enumerate(program.code):
        if pc in labels:
            lines.append(f"L{pc}:")
        if ins.op in _BRANCHES:
            lines.append(f"{ins.op} L{ins.arg}")
        elif ins.arg is not None:
            lines.append(f"{ins.op} {ins.arg}")
        else:
            lines.append(ins.op)
    text = "\n".join(lines) + "\n"
    if len(text) > MAX_SOURCE:
        raise ChalkError("limit", "rendered assembly would exceed the source limit",
                         Span(0, 0))
    return text
