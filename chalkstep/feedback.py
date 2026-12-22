"""Capture evidence in the grading run, before later steps evict it."""
from __future__ import annotations

from collections.abc import Iterator

from .model import display
from .profile import Profile
from .verify import stack_effect
from .vm import Machine, Trace

HISTORY = 1024
MAX_NODES = 12


def _point(vm: Machine, kind: str, pc: int, values: list[dict]) -> dict:
    ins = vm.program.code[pc]
    line, column = vm.source_map.location(ins.span.start)
    span = ins.span
    text = vm.program.source[span.start:min(span.end, span.start + 64)]
    last = vm.decisions(1)
    branch = None
    if last:
        decision = last[0]
        origin = vm.why(branch=decision.step, max_nodes=MAX_NODES)
        branch = {"decision": decision.report(), "origin": origin.report()}
    return {"kind": kind, "step": vm.steps + int(kind == "fault"), "pc": pc, "op": ins.op,
            "committed": kind != "fault", "line": line, "column": column,
            "start": span.start, "end": span.end, "source": display(text),
            "history_start": vm.steps - vm.history_size + 1,
            "values": values, "last_branch": branch}


class FeedbackProfile(Profile):
    """A per-case observer of the same stream used to measure coverage."""

    def begin(self, expected: tuple[int, ...] | None) -> None:
        self.expected = expected
        self.printed = None
        # A rejected input row never reaches _events. Discard the previous VM.
        self.current = None

    def _events(self, machine: Machine) -> Iterator[Trace]:
        self.current = machine
        for event in machine.trace():
            if event.printed is not None and self.expected is not None and self.printed is None:
                ordinal = machine.output_count
                if ordinal > len(self.expected) or event.printed != self.expected[ordinal - 1]:
                    value = machine.why(output=ordinal, max_nodes=MAX_NODES)
                    self.printed = _point(machine, "print", event.pc, [value.report()])
            yield event

    def explain(self, difference: dict) -> dict:
        vm = self.current
        if vm is None:
            return {"kind": "input"}
        if not vm.halted:
            # An execution fault takes precedence over a wrong prefix.
            count, _ = stack_effect(vm.instruction.op)
            size = len(vm.stack)
            values = [vm.why(stack=i, max_nodes=MAX_NODES).report()
                      for i in range(size - count, size)]
            return _point(vm, "fault", vm.pc, values)
        if self.printed is not None:
            return self.printed
        field = difference["field"]
        if field.startswith(("globals.", "bindings.")):
            name = field.split(".", 1)[1]
            values = []
            if name in vm.variables:
                values.append(vm.why(name=name, max_nodes=MAX_NODES).report())
            return _point(vm, "binding", vm.pc, values)
        return _point(vm, "halt", vm.pc, [])


def _origins(value: dict) -> list[str]:
    rows = [f"    {value['target']} = {value['value']}"]
    for node in value["nodes"]:
        arg = "" if node["arg"] is None else f" {node['arg']}"
        parents = ", ".join(f"#{p}" if p is not None else "?"
                            for p in node["parents"])
        operands = f"  <- {parents}" if parents else ""
        rows.append(f"      #{node['step']}  {node['line']}:{node['column']}  "
                    f"{node['op']}{arg} = {node['value']}{operands}")
    if not value["complete"]:
        reason = "older history unavailable" if value["truncated_by"] == "history" else "node limit reached"
        rows.append(f"      incomplete  {reason}")
    return rows


def render_feedback(point: dict) -> list[str]:
    if point["kind"] == "input":
        return ["  Inputs failed validation before the first instruction."]
    label = "step" if point["committed"] else "attempt"
    rows = [f"  {label} #{point['step']}  pc={point['pc']}  {point['op']}  "
            f"@{point['line']}:{point['column']}  {point['source']}".rstrip()]
    for value in point["values"]:
        rows.extend(_origins(value))
    if point["last_branch"] is not None:
        rows.append("    Last observed decision")
        rows.extend(_origins(point["last_branch"]["origin"]))
    return rows
