"""Recover concrete value dependencies without replaying or mutating execution."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from .model import Span
from .verify import stack_effect

if TYPE_CHECKING:
    from .vm import Machine


@dataclass(frozen=True, slots=True)
class Decision:
    """The condition and possible successors of one dynamic JZ."""
    step: int
    pc: int
    span: Span
    line: int
    column: int
    value: int
    zero_pc: int

    @property
    def nonzero_pc(self) -> int:
        return self.pc + 1

    @property
    def outcome(self) -> str:
        return "zero" if self.value == 0 else "nonzero"

    @property
    def next_pc(self) -> int:
        return self.zero_pc if self.value == 0 else self.nonzero_pc

    def report(self) -> dict:
        return asdict(self) | {"outcome": self.outcome, "next_pc": self.next_pc,
                               "nonzero_pc": self.nonzero_pc}

    def render(self) -> str:
        return (f"#{self.step}  pc={self.pc}  {self.line}:{self.column}  JZ {self.zero_pc}"
                f"  test={self.value}  {self.outcome} -> pc={self.next_pc}")


def _decision(vm: Machine, step: int, pc: int, value: int) -> Decision:
    ins = vm.program.code[pc]
    line, column = vm.source_map.location(ins.span.start)
    return Decision(step, pc, ins.span, line, column, value, ins.arg)


def decisions(vm: Machine, limit: int) -> tuple[Decision, ...]:
    if type(limit) is not int or not 1 <= limit <= 1024:
        raise ValueError("decision count must be an integer from 1 to 1024")
    rows = []
    for offset, entry in enumerate(reversed(vm._history)):
        if vm.program.code[entry.pc].op == "JZ":
            rows.append(_decision(vm, vm.steps - offset, entry.pc, entry.operands[0]))
            if len(rows) == limit:
                break
    return tuple(reversed(rows))


def _find_branch(vm: Machine, step: int) -> Decision:
    if type(step) is not int or not vm.steps - vm.history_size < step <= vm.steps:
        raise ValueError("select a retained branch step, use decisions to list them")
    entry = vm._history[step - vm.steps - 1]
    if vm.program.code[entry.pc].op != "JZ":
        raise ValueError("that step is not a conditional jump, use decisions to list them")
    return _decision(vm, step, entry.pc, entry.operands[0])


@dataclass(frozen=True, slots=True)
class Origin:
    """A dynamic instruction and its data dependencies in operand order."""
    step: int
    pc: int
    op: str
    arg: int | None
    span: Span
    line: int
    column: int
    value: int
    operands: tuple[int, ...]
    parents: tuple[int | None, ...]


@dataclass(frozen=True, slots=True)
class Provenance:
    target: str
    value: int
    root: int | None
    nodes: tuple[Origin, ...]
    truncated_by: str | None

    @property
    def complete(self) -> bool:
        return self.truncated_by is None

    def report(self) -> dict:
        """JSON-compatible tree of records with shared nodes referenced by step."""
        return asdict(self) | {"complete": self.complete}

    def render(self) -> str:
        rows = [f"{self.target} = {self.value}"]
        for node in self.nodes:
            arg = "" if node.arg is None else f" {node.arg}"
            inputs = ", ".join(
                f"#{step}" if step is not None else f"? ({value})"
                for step, value in zip(node.parents, node.operands))
            location = f"{node.line}:{node.column}"
            from_steps = "  <- " + inputs if inputs else ""
            rows.append(f"  #{node.step}  pc={node.pc}  {location}  "
                        f"{node.op}{arg} = {node.value}{from_steps}")
        if self.truncated_by:
            reason = ("retained history exhausted" if self.truncated_by == "history"
                      else "node limit reached")
            rows.append(f"  incomplete  {reason}")
        return "\n".join(rows)


# A demand identifies all consumers of the same value. Stack indices are
# absolute from the bottom so unrelated changes above them require no work.
_Cell = tuple[str, int]


@dataclass(slots=True)
class _Demand:
    value: int
    uses: list[tuple[int, int]]


def explain_value(vm: Machine, *, name: str | None, slot: int | None,
                  output: int | None, stack: int | None, branch: int | None,
                  max_nodes: int) -> Provenance:
    """Read the machine's private undo log once, from newest to oldest."""
    if type(max_nodes) is not int or not 1 <= max_nodes <= 1024:
        raise ValueError("max_nodes must be an integer from 1 to 1024")
    if sum(v is not None for v in (name, slot, output, stack, branch)) != 1:
        raise ValueError("select exactly one variable, slot, output, stack entry or branch")

    if name is not None:
        if type(name) is not str:
            raise ValueError("expected a visible variable name")
        # Match the shadowing order used by Machine.variables.
        slot = next((i for i in reversed(range(len(vm.program.slots)))
                     if vm.program.slots[i] == name and vm._slots[i] is not None), None)
        if slot is None:
            raise ValueError("no visible variable with that name")

    pending: dict[_Cell, _Demand] = {}
    ordinal = len(vm._output)
    if slot is not None:
        if type(slot) is not int or not 0 <= slot < len(vm._slots) or vm._slots[slot] is None:
            raise ValueError("select an initialized slot by zero-based index")
        target, value = f"{vm.program.slots[slot]} (slot {slot})", vm._slots[slot]
        pending["slot", slot] = _Demand(value, [])
    elif stack is not None:
        if type(stack) is not int or not 0 <= stack < len(vm._stack):
            raise ValueError("select a stack entry by zero-based index from the bottom")
        target, value = f"stack {stack}", vm._stack[stack]
        pending["stack", stack] = _Demand(value, [])
    elif branch is not None:
        row = _find_branch(vm, branch)
        target = f"branch #{branch} ({row.outcome} -> pc={row.next_pc})"
        value = row.value
    else:
        if type(output) is not int or not 1 <= output <= ordinal:
            raise ValueError("select an existing output by one-based index")
        target, value = f"output {output}", vm._output[output - 1]

    # Keep provisional parent links separate until earlier producers are found.
    records = []
    links: dict[int, list[int | None]] = {}
    truncated_by = "history"
    for offset, entry in enumerate(reversed(vm._history)):
        step = vm.steps - offset
        pc = entry.pc
        inst = vm.program.code[pc]
        op, arg = inst.op, inst.arg
        consumed, produced = stack_effect(op)
        base = vm.verification.heights[pc] - consumed
        if op == "JZ" and step == branch:
            # This event consumed the chosen condition. Start at its operand
            # on the pre-instruction stack, independently of later decisions.
            demand = _Demand(value, [])
        elif op == "PRINT":
            ordinal -= 1
            if ordinal + 1 != output:
                continue
            demand = _Demand(value, [])
        elif produced:
            demand = pending.pop(("stack", base), None)
        elif op in ("STORE", "INPUT"):
            demand = pending.pop(("slot", arg), None)
        else:
            continue
        if demand is None:
            continue

        for child, index in demand.uses:
            links[child][index] = step
        operands = (demand.value,) if op == "LOAD" else entry.operands
        links[step] = [None] * len(operands)
        records.append((step, pc, inst, demand.value, operands))
        # Pop before enqueuing. In-place arithmetic overwrites its left operand.
        for i, operand in enumerate(operands):
            cell = ("slot", arg) if op == "LOAD" else ("stack", base + i)
            if cell not in pending:
                pending[cell] = _Demand(operand, [])
            pending[cell].uses.append((step, i))

        if not pending:
            truncated_by = None
            break
        if len(records) == max_nodes:
            truncated_by = "max_nodes"
            break

    nodes = []
    for step, pc, inst, result, values in reversed(records):
        line, column = vm.source_map.location(inst.span.start)
        nodes.append(Origin(step, pc, inst.op, inst.arg, inst.span, line, column,
                            result, values, tuple(links[step])))
    root = nodes[-1].step if nodes else None
    return Provenance(target, value, root, tuple(nodes), truncated_by)
