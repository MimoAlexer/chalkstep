"""One-step questions for the debugger or a classroom host."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .model import MAX_INT, MIN_INT, ChalkError
from .verify import stack_effect
from .vm import Machine, Trace


@dataclass(frozen=True, slots=True)
class Question:
    step: int
    pc: int
    op: str
    line: int
    column: int
    before: tuple[int, ...]
    prompt: str
    answer: str
    explanation: str

    def check(self, reply: str) -> bool:
        """Check a single answer token, without interpreting it as an expression."""
        if type(reply) is not str or len(reply) > 64:
            raise ValueError("expected a short text answer")
        reply = reply.strip()
        if reply in ("ok", "unset", "halt", "fault", "limit"):
            return reply == self.answer
        if re.fullmatch(r"[+-]?[0-9]{1,19}", reply) and MIN_INT <= int(reply) <= MAX_INT:
            return str(int(reply)) == self.answer
        raise ValueError("answer with a signed 64-bit integer, ok, unset, halt, fault or limit")


def _answer(event: Trace) -> str:
    if event.op == "HALT":
        return "halt"
    if event.op == "ASSERT":
        return "ok"
    if event.write is not None:
        return str(event.write[2]) if event.write[2] is not None else "unset"
    if event.printed is not None:
        return str(event.printed)
    if stack_effect(event.op)[1]:
        return str(event.after[-1])
    return str(event.next_pc)


def _effect(vm: Machine, event: Trace) -> str:
    parts = [f"stack={list(event.before)} -> {list(event.after)}"]
    if event.write is not None:
        slot, old, new = event.write
        before = "unset" if old is None else str(old)
        after = "unset" if new is None else str(new)
        parts.append(f"{vm.program.slots[slot]}[{slot}] {before} -> {after}")
    if event.printed is not None:
        parts.append(f"print {event.printed}")
    if event.op == "ASSERT":
        parts.append("assertion passed")
    if event.op == "JZ":
        parts.append("zero branch" if event.before[-1] == 0 else "nonzero fallthrough")
    parts.append("halt" if event.next_pc is None else f"next pc={event.next_pc}")
    return "  ".join(parts)


def question(vm: Machine) -> Question:
    """Ask about the current instruction. A potential fault is an answer too."""
    return _question(vm, include_limits=True)


def _question(vm: Machine, *, include_limits: bool) -> Question:
    if vm.halted:
        raise ValueError("already halted, no next instruction")
    ins = vm.instruction
    op, arg = ins.op, ins.arg
    code = op if arg is None else f"{op} {arg}"
    line, column = vm.source_map.location(ins.span.start)
    prefix = f"#{vm.steps + 1}  pc={vm.pc}  {code}  @{line}:{column}"
    choices = " (or fault / limit)" if include_limits else " (or fault)"
    if op in ("INPUT", "STORE", "CLEAR"):
        ask = f"New value of {vm.program.slots[arg]}[{arg}] (integer or unset)?"
    elif op == "PRINT":
        ask = "Which integer is printed?"
    elif op == "ASSERT":
        ask = "Does the assertion pass?"
        choices = " (ok / fault / limit)" if include_limits else " (ok / fault)"
    elif op == "HALT":
        ask = "Does execution end?"
        choices = " (halt / limit)"
    elif stack_effect(op)[1]:
        ask = "New top of stack?"
    else:
        ask = "Next PC?"
    try:
        event = vm.preview()
    except ChalkError as error:
        answer = "limit" if error.phase == "limit" else "fault"
        explanation = f"{prefix}  {answer}  {error.message}  state unchanged"
    else:
        answer = _answer(event)
        explanation = f"{prefix}  {_effect(vm, event)}"
    prompt = f"{prefix}  stack={list(vm.stack)}  {ask}{choices}"
    return Question(vm.steps + 1, vm.pc, op, line, column, vm.stack, prompt, answer, explanation)
