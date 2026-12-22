"""Bounded virtual machine and deterministic source-level debugger."""
from __future__ import annotations

from bisect import bisect_right
from collections import deque
from copy import copy
from dataclasses import dataclass
from typing import Iterator

from .arithmetic import binary
from .compiler import compile_source
from .inputs import bind
from .model import (
    DEFAULT_LIMIT, STOP_OPS, ChalkError, Frame, Instruction, Program, Result, SourceMap, Span,
    Invocation, OutputLimit, checked, require_limit, require_output_limit,
)
from .probe import MAX_PROBES, Probe
from .provenance import Decision, Provenance, decisions, explain_value
from .verify import stack_effect, verify

MAX_HISTORY = 65_536
_WRITES = frozenset({"INPUT", "STORE", "CLEAR"})


@dataclass(frozen=True, slots=True)
class Change:
    """A watchpoint hit refers to the last committed instruction."""
    pc: int
    slot: int
    name: str
    old: int | None
    new: int | None


@dataclass(frozen=True, slots=True)
class _Undo:
    # At most two consumed integers and one overwritten slot per instruction.
    pc: int
    operands: tuple[int, ...]
    old_slot: int | None


@dataclass(frozen=True, slots=True)
class Trace:
    """One instruction transition. The next PC is None only after HALT."""
    step: int
    pc: int
    op: str
    arg: int | None
    start: int
    end: int
    line: int
    column: int
    before: tuple[int, ...]
    after: tuple[int, ...]
    next_pc: int | None
    # Slot index, previous value, new value. None as a value means unset.
    write: tuple[int, int | None, int | None] | None
    printed: int | None


class Machine:
    """An isolated execution of a verified Program. Each instance owns its state."""

    def __init__(self, program: Program, *, limit: int = DEFAULT_LIMIT,
                 inputs: dict[str, int] | None = None, history: int = 0,
                 output_limit: int | None = None):
        require_limit(limit)
        require_output_limit(output_limit)
        self._output_limit = output_limit
        if type(history) is not int or not 0 <= history <= MAX_HISTORY:
            raise ValueError(f"history must be an integer from 0 to {MAX_HISTORY}")
        self._history: deque[_Undo] = deque(maxlen=history)
        self.verification = verify(program)
        self._program = program
        self._frame_sites = tuple(f.site for f in program.frames)
        self._parents: list[int] = []
        for index, frame in enumerate(program.frames):
            parent = index - 1
            while parent >= 0 and frame.site >= program.frames[parent].end:
                parent = self._parents[parent]
            self._parents.append(parent)
        self._limit = limit
        self._required = tuple((program.slots[i.arg], i.span)
                               for i in program.code if i.op == "INPUT")
        self._inputs = bind(self._required, inputs)
        self.source_map = SourceMap(program.source)
        self._lines = {pc: self.source_map.location(ins.span.start)[0]
                       for pc, ins in enumerate(program.code) if ins.op in STOP_OPS}
        self.executable_lines = frozenset(self._lines.values())
        self._breakpoints: set[int] = set()
        self._pc_breakpoints: set[int] = set()
        self._watchpoints: set[str] = set()
        self._conditions: dict[int, Probe] = {}
        self.restart()

    @property
    def inputs(self) -> dict[str, int]:
        return dict(self._inputs)

    def restart(self, *, inputs: dict[str, int] | None = None,
                limit: int | None = None) -> None:
        """Rewind, retaining breakpoints and, unless replaced, the original inputs."""
        if limit is not None:
            require_limit(limit)
        if inputs is not None:
            self._inputs = bind(self._required, inputs)
        if limit is not None:
            self._limit = limit
        self._pc = self._steps = self._spent = 0
        self._history.clear()
        self._last_watch: Change | None = None
        self._last_condition_error: ChalkError | None = None
        self._stack: list[int] = []
        self._slots: list[int | None] = [None] * len(self.program.slots)
        self._output: list[int] = []
        self._halted = False
        self._paused_at: int | None = None

    @property
    def program(self) -> Program:
        return self._program

    @property
    def pc(self) -> int:
        return self._pc

    @property
    def steps(self) -> int:
        return self._steps

    @property
    def spent(self) -> int:
        """Work charged since restart, including any undone instructions."""
        return self._spent

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def output_limit(self) -> int | None:
        return self._output_limit

    @property
    def history_capacity(self) -> int:
        return self._history.maxlen

    @property
    def history_size(self) -> int:
        return len(self._history)

    @property
    def halted(self) -> bool:
        return self._halted

    @property
    def instruction(self) -> Instruction:
        return self.program.code[self.pc]

    @property
    def stack(self) -> tuple[int, ...]:
        return tuple(self._stack)

    @property
    def slots(self) -> tuple[int | None, ...]:
        return tuple(self._slots)

    @property
    def output(self) -> tuple[int, ...]:
        return tuple(self._output)

    @property
    def output_count(self) -> int:
        """Number of logical PRINT values, without copying the output log."""
        return len(self._output)

    def output_slice(self, start: int = 0, count: int = 64) -> tuple[int, ...]:
        """Copy at most count logical PRINT values starting at a zero-based index."""
        if type(start) is not int or not 0 <= start <= len(self._output):
            raise ValueError("output start must be between 0 and output_count")
        if type(count) is not int or count < 0:
            raise ValueError("output count must be a nonnegative integer")
        return tuple(self._output[start:start + count])

    @property
    def last_output(self) -> int | None:
        """Latest retained output, with no copy of previous values."""
        return self._output[-1] if self._output else None

    @property
    def variables(self) -> dict[str, int]:
        """Names in scope for compiler-produced code, including lexical shadowing."""
        return self._visible(self._slots)

    def _visible(self, slots: list[int | None]) -> dict[str, int]:
        return {k: v for k, v in zip(self.program.slots, slots) if v is not None}

    @property
    def frames(self) -> tuple[Frame, ...]:
        """Inlined calls active at this PC, ordered outermost to innermost."""
        index = bisect_right(self._frame_sites, self.pc) - 1
        active = []
        while index >= 0:
            frame = self.program.frames[index]
            if self.pc < frame.end:
                active.append(frame)
            index = self._parents[index]
        return tuple(reversed(active))

    @property
    def breakpoints(self) -> frozenset[int]:
        return frozenset(self._breakpoints)

    @property
    def pc_breakpoints(self) -> frozenset[int]:
        return frozenset(self._pc_breakpoints)

    def add_pc_breakpoint(self, pc: int) -> None:
        """Stop immediately before any verified opcode, including PC 0 or HALT."""
        if type(pc) is not int or not 0 <= pc < len(self.program.code):
            raise ValueError("instruction address outside the program")
        self._pc_breakpoints.add(pc)

    def remove_pc_breakpoint(self, pc: int) -> None:
        if type(pc) is not int or pc not in self._pc_breakpoints:
            raise ValueError("no breakpoint at that instruction address")
        self._pc_breakpoints.remove(pc)
        if self._paused_at == pc and pc not in self._lines:
            self._paused_at = None

    @property
    def conditions(self) -> dict[int, str]:
        return {line: probe.text for line, probe in self._conditions.items()}

    @property
    def last_condition_error(self) -> ChalkError | None:
        return self._last_condition_error

    def decisions(self, limit: int = 10) -> tuple[Decision, ...]:
        """List the latest retained branch decisions in execution order."""
        return decisions(self, limit)

    def why(self, *, name: str | None = None, slot: int | None = None,
            output: int | None = None, stack: int | None = None,
            branch: int | None = None, max_nodes: int = 64) -> Provenance:
        """Explain one current value from retained history without running code.

        Use a visible name, zero-based slot or stack index, or one-based
        output number or retained branch step. Unknown parents are None.
        """
        return explain_value(self, name=name, slot=slot, output=output,
                             stack=stack, branch=branch, max_nodes=max_nodes)

    def inspect(self, expression: str) -> int:
        """Evaluate one read-only language expression without advancing this VM."""
        return Probe(expression, self.program.slots).read(self.variables)

    def add_breakpoint(self, line: int, *, condition: str | None = None) -> None:
        if type(line) is not int or line not in self.executable_lines:
            raise ValueError(f"line {line} has no statement start")
        if condition is None:
            self._conditions.pop(line, None)
        else:
            if line not in self._conditions and len(self._conditions) >= MAX_PROBES:
                raise ValueError(f"at most {MAX_PROBES} conditional breakpoints")
            self._conditions[line] = Probe(condition, self.program.slots)
        self._breakpoints.add(line)

    def remove_breakpoint(self, line: int) -> None:
        if type(line) is not int or line not in self._breakpoints:
            raise ValueError(f"no breakpoint at line {line}")
        self._breakpoints.remove(line)
        self._conditions.pop(line, None)

    @property
    def watchpoints(self) -> frozenset[str]:
        return frozenset(self._watchpoints)

    @property
    def last_watch(self) -> Change | None:
        return self._last_watch

    def watch(self, name: str) -> None:
        """Stop on changes to any slot with this name, including scope exits."""
        if type(name) is not str or name not in self.program.slots:
            raise ValueError("no such variable in this program")
        self._watchpoints.add(name)

    def unwatch(self, name: str) -> None:
        if type(name) is not str or name not in self._watchpoints:
            raise ValueError("no watchpoint for that name")
        self._watchpoints.remove(name)

    def recent(self, limit: int = 10) -> tuple[Trace, ...]:
        """Rebuild the last retained events without executing or undoing code."""
        if type(limit) is not int or not 1 <= limit <= 1024:
            raise ValueError("history count must be an integer from 1 to 1024")
        after, slots, following = self.stack, self._slots.copy(), self.pc
        records = []
        for offset, delta in enumerate(reversed(self._history)):
            pc = delta.pc
            ins = self.program.code[pc]
            _, produced = stack_effect(ins.op)
            before = (after[:-produced] if produced else after) + delta.operands
            write = None
            if ins.op in _WRITES:
                write = (ins.arg, delta.old_slot, slots[ins.arg])
                slots[ins.arg] = delta.old_slot
            printed = delta.operands[0] if ins.op == "PRINT" else None
            line, column = self.source_map.location(ins.span.start)
            records.append(Trace(self.steps - offset, pc, ins.op, ins.arg,
                                 ins.span.start, ins.span.end, line, column,
                                 before, after, None if ins.op == "HALT" else following,
                                 write, printed))
            if len(records) == limit:
                break
            after, following = before, pc
        return tuple(reversed(records))

    def rewind(self, step: int) -> None:
        """Move immediately before the selected one-based committed step."""
        if type(step) is not int or not self.steps - self.history_size < step <= self.steps:
            raise ValueError("select a retained step, use history to list recent instructions")
        for _ in range(self.steps - step + 1):
            self.back()

    def seek(self, step: int) -> str:
        """Position before a one-based step, ignoring intermediate debugger stops.

        Earlier targets must be retained. Every forward commit spends budget.
        On a fault the successful prefix remains available for inspection.
        """
        if type(step) is not int or step <= 0:
            raise ValueError("expected a positive step number")
        if step <= self.steps:
            self.rewind(step)
        else:
            while not self.halted and self.steps < step - 1:
                self._advance()
        if self.halted:
            return "halt"
        self._last_watch = None
        self._last_condition_error = None
        self._paused_at = self.pc if self.pc in self._lines or self.pc in self._pc_breakpoints else None
        return "seek"

    def reverse_continue(self) -> str:
        """Find an earlier debugger stop using the current breakpoints and watches.

        Search a private slot snapshot first. Each candidate has a strictly
        earlier logical time. A breakpoint before the next event wins a tie
        with a watchpoint after the preceding write.
        """
        slots = self._slots.copy()
        for offset, delta in enumerate(reversed(self._history)):
            step = self.steps - offset
            pc, ins = delta.pc, self.program.code[delta.pc]
            if ins.op in _WRITES:
                slot = ins.arg
                name, new = self.program.slots[slot], slots[slot]
                slots[slot] = delta.old_slot
                if offset and delta.old_slot != new and name in self._watchpoints:
                    self.rewind(step + 1)
                    self._paused_at = None
                    self._last_watch = Change(pc, slot, name, delta.old_slot, new)
                    return "watchpoint"
            if pc in self._pc_breakpoints:
                self.rewind(step)
                return "breakpoint"
            line = self._lines.get(pc)
            if line not in self._breakpoints:
                continue
            condition = self._conditions.get(line)
            if condition is not None:
                try:
                    if not condition.read(self._visible(slots)):
                        continue
                except ChalkError as error:
                    self.rewind(step)
                    self._last_condition_error = error
                    return "condition-error"
            self.rewind(step)
            return "breakpoint"
        raise ValueError("no earlier matching stop in retained history")

    def back(self) -> str:
        """Undo one committed instruction without refunding its budget."""
        if not self._history:
            raise ValueError("no earlier instruction in retained history")
        delta = self._history.pop()
        self._pc = delta.pc
        inst = self.instruction
        _, produced = stack_effect(inst.op)
        if produced:
            del self._stack[-produced:]
        self._stack.extend(delta.operands)
        if inst.op in _WRITES:
            self._slots[inst.arg] = delta.old_slot
        if inst.op == "PRINT":
            self._output.pop()
        self._steps -= 1
        self._halted = False
        self._last_watch = None
        self._last_condition_error = None
        self._paused_at = self.pc if self.pc in self._lines or self.pc in self._pc_breakpoints else None
        return "instruction"

    def previous_statement(self) -> str:
        """Rewind through the last executed source marker, or fail without moving."""
        for count, delta in enumerate(reversed(self._history), 1):
            if delta.pc in self._lines:
                break
        else:
            raise ValueError("no earlier statement in retained history")
        self.rewind(self.steps - count + 1)
        return "statement"

    def _advance(self) -> None:
        """Commit one instruction. All possible language faults precede mutation."""
        try:
            ins = self.instruction
            if self._spent >= self._limit:
                raise ChalkError("limit", f"instruction limit {self._limit} reached", ins.span)
            op, arg = ins.op, ins.arg
            stack = self._stack
            following = self._pc + 1
            if self._history.maxlen:
                consumed, _ = stack_effect(op)
                delta = _Undo(self.pc, tuple(stack[-consumed:]) if consumed else (),
                              self._slots[arg] if op in _WRITES else None)
            if op == "PUSH":
                stack.append(arg)
            elif op == "INPUT":
                self._slots[arg] = self._inputs[self.program.slots[arg]]
            elif op == "LOAD":
                stack.append(self._slots[arg])
            elif op == "STORE":
                self._slots[arg] = stack.pop()
            elif op == "CLEAR":
                self._slots[arg] = None
            elif op == "JUMP":
                following = arg
            elif op == "JZ":
                if stack.pop() == 0:
                    following = arg
            elif op == "PRINT":
                if self._output_limit is not None and len(self._output) >= self._output_limit:
                    raise OutputLimit(self._output_limit, ins.span)
                self._output.append(stack.pop())
            elif op == "ASSERT":
                if not stack[-1]:
                    raise ChalkError("runtime", "assertion failed", ins.span)
                stack.pop()
            elif op == "NEG":
                stack[-1] = checked(-stack[-1], ins.span)
            elif op == "NOT":
                stack[-1] = int(not stack[-1])
            elif op == "BOOL":
                stack[-1] = int(bool(stack[-1]))
            elif op == "HALT":
                self._halted = True
                following = self._pc
            elif op not in STOP_OPS:
                value = binary(op, stack[-2], stack[-1], ins.span)
                stack[-2:] = [value]
        except ChalkError as error:
            # Recover the inlined call chain only on a rejected attempt.
            # The current PC still identifies the instruction that failed.
            error.source_map = self.source_map
            error.calls = tuple(
                Invocation(self.program.source[f.call.start:f.call.end], f.call,
                           self.program.code[f.site].span) for f in self.frames
            )
            raise
        if self._history.maxlen:
            self._history.append(delta)
        self._last_watch = None
        self._last_condition_error = None
        self._steps += 1
        self._spent += 1
        self._pc = following
        self._paused_at = None

    def preview(self) -> Trace | None:
        """Predict step() without committing, charging work or evicting history.

        A single instruction only reads the prior output length. Give the
        shadow its remaining allowance and a private, empty output buffer.
        """
        if self.halted:
            return None
        shadow = copy(self)
        shadow._stack = self._stack.copy()
        shadow._slots = self._slots.copy()
        shadow._history = deque(maxlen=0)
        shadow._output = []
        if self._output_limit is not None:
            shadow._output_limit = self._output_limit - len(self._output)
        try:
            return shadow.step()
        except OutputLimit as exc:
            # Diagnostics name the original cap even after earlier PRINTs.
            error = OutputLimit(self._output_limit, exc.span)
            error.source_map, error.calls = exc.source_map, exc.calls
            raise error from None

    def step(self) -> Trace | None:
        """Execute exactly one opcode, even when stopped on a breakpoint."""
        if self.halted:
            return None
        pc, ins, before = self.pc, self.instruction, self.stack
        changes = ins.op in _WRITES
        old = self._slots[ins.arg] if changes else None
        self._advance()
        write = (ins.arg, old, self._slots[ins.arg]) if changes else None
        line, column = self.source_map.location(ins.span.start)
        return Trace(self.steps, pc, ins.op, ins.arg, ins.span.start, ins.span.end,
                     line, column, before, self.stack, None if self.halted else self.pc,
                     write, self._output[-1] if ins.op == "PRINT" else None)

    def trace(self) -> Iterator[Trace]:
        """Yield committed steps until halt. Ignores breakpoints."""
        while (event := self.step()) is not None:
            yield event

    def resume(self) -> str:
        """Stop before a breakpoint or just after a watched slot changes."""
        return self._continue(None)

    def run_for(self, quantum: int) -> str:
        """Cooperatively yield after at most quantum instructions, respecting debug stops."""
        require_limit(quantum)
        return self._continue(self._spent + quantum)

    def run_to_output(self) -> str:
        """Stop after one more PRINT, or on a normal debugger stop."""
        return self._continue(None, stop_at="PRINT")

    def run_to_branch(self) -> str:
        """Stop just after the next conditional jump or at a normal debugger stop."""
        return self._continue(None, stop_at="JZ")

    def _continue(self, until: int | None, *, stop_at: str | None = None) -> str:
        self._last_watch = None
        self._last_condition_error = None
        while not self.halted:
            if self.pc != self._paused_at and self.pc in self._pc_breakpoints:
                # An unconditional address stop wins over any line condition.
                self._paused_at = self.pc
                return "breakpoint"
            line = self._lines.get(self.pc)
            if self.pc != self._paused_at and line in self._breakpoints:
                condition = self._conditions.get(line)
                try:
                    hit = condition is None or condition.read(self.variables) != 0
                except ChalkError as error:
                    self._last_condition_error = error
                    self._paused_at = self.pc
                    return "condition-error"
                if hit:
                    self._paused_at = self.pc
                    return "breakpoint"
            if until is not None and self._spent >= until:
                return "yield"
            if self._watchpoints and self.instruction.op in _WRITES:
                pc, slot = self.pc, self.instruction.arg
                name = self.program.slots[slot]
                old = self._slots[slot]
                self._advance()
                new = self._slots[slot]
                if old != new and name in self._watchpoints:
                    self._last_watch = Change(pc, slot, name, old, new)
                    return "watchpoint"
            else:
                stopping = stop_at is not None and self.instruction.op == stop_at
                self._advance()
                if stopping:
                    return "output" if stop_at == "PRINT" else "branch"
        return "halt"

    def finish(self) -> str:
        """Run until the innermost active expression has produced its result."""
        calls = self.frames
        if not calls:
            raise ValueError("no active function with a recorded return position")
        end = calls[-1].end
        # Verification proves the forward-only range cannot escape elsewhere.
        while self.pc != end:
            self._advance()
        if self.pc in self._lines:
            self._paused_at = self.pc
        return "return"

    def step_over(self) -> str:
        """Finish the current function, or advance to the next statement MARK."""
        if self.frames:
            return self.finish()
        while not self.halted:
            self._advance()
            if self.instruction.op == "MARK":
                self._paused_at = self.pc
                return "statement"
        return "halt"

    def next_statement(self) -> str:
        """Advance at least one opcode and stop before the next statement."""
        while not self.halted:
            self._advance()
            if self.pc in self._lines:
                self._paused_at = self.pc
                return "statement"
        return "halt"

    def run(self) -> Result:
        """Run to completion from the current PC, ignoring breakpoints."""
        while not self.halted:
            self._advance()
        return Result(self.output, self.variables, self.steps)


def run(source: str, *, limit: int = DEFAULT_LIMIT, name: str = "<input>",
        inputs: dict[str, int] | None = None, optimize: bool = False,
        output_limit: int | None = None) -> Result:
    program = compile_source(source, name, optimize=optimize)
    return Machine(program, limit=limit, inputs=inputs, output_limit=output_limit).run()
