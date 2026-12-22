"""Coalesce committed instructions into bounded source-level observations."""
from __future__ import annotations

from .model import DEFAULT_LIMIT, ChalkError, Program, display
from .vm import Machine, Trace
from .walk import MAX_ROWS, _excerpt, _fault, _finish

SAMPLES = 4


class _Visit:
    """Track aggregated effects, never an unbounded list of instructions."""

    def __init__(self, vm: Machine, number: int):
        span = vm.instruction.span
        line, column = vm.source_map.location(span.start)
        self.row = {
            "visit": number, "first_step": vm.steps + 1, "pc": vm.pc,
            "marked": vm.instruction.op == "MARK", "line": line, "column": column,
            "start": span.start, "end": span.end,
            "source": _excerpt(vm.program, span.start, span.end), "peak_stack": len(vm.stack),
            "branch_count": 0, "branches": [], "call_count": 0, "calls": [],
            "print_count": 0, "prints": [], "assertions": 0,
        }
        self.writes = {}

    def add(self, event: Trace, program: Program, names: dict[int, str]) -> None:
        row = self.row
        row["peak_stack"] = max(row["peak_stack"], len(event.after))
        if event.write is not None:
            slot, old, new = event.write
            if slot not in self.writes:
                self.writes[slot] = {"slot": slot, "name": program.slots[slot],
                                     "old": old, "count": 0}
            self.writes[slot]["new"] = new
            self.writes[slot]["count"] += 1
        elif event.op == "JZ":
            row["branch_count"] += 1
            if row["branch_count"] <= SAMPLES:
                row["branches"].append({"step": event.step, "pc": event.pc,
                                        "value": event.before[-1], "next_pc": event.next_pc})
        elif event.op == "SITE":
            row["call_count"] += 1
            if row["call_count"] <= SAMPLES:
                row["calls"].append({"step": event.step, "pc": event.pc, "name": names.get(event.pc)})
        elif event.printed is not None:
            row["print_count"] += 1
            if row["print_count"] <= SAMPLES:
                row["prints"].append(event.printed)
        elif event.op == "ASSERT":
            row["assertions"] += 1

    def finish(self, vm: Machine, partial: bool) -> dict:
        return self.row | {"last_step": vm.steps, "partial": partial,
                           "next_pc": None if vm.halted else vm.pc,
                           "writes": list(self.writes.values())}


def statement_walk(program: Program, *, inputs: dict[str, int] | None = None, start: int = 1,
                   count: int = 20, limit: int = DEFAULT_LIMIT, output_limit: int | None = None) -> dict:
    """Group by executed MARK instructions and retain at most count visits."""
    if type(start) is not int or start < 1:
        raise ValueError("start must be a positive one-based visit")
    if type(count) is not int or not 1 <= count <= MAX_ROWS:
        raise ValueError(f"count must be between 1 and {MAX_ROWS}")
    vm = Machine(program, limit=limit, inputs=inputs, output_limit=output_limit)
    names = {f.site: program.source[f.call.start:f.call.end] for f in program.frames}
    rows = []
    visits = 0
    fault = None
    while not vm.halted and len(rows) < count:
        before = vm.steps
        visit = _Visit(vm, visits + 1) if visits + 1 >= start else None
        try:
            while True:
                event = vm.step()
                if visit is not None:
                    visit.add(event, program, names)
                if vm.halted or vm.instruction.op == "MARK":
                    break
        except ChalkError as exc:
            fault = _fault(vm, exc)
        if vm.steps > before:
            visits += 1
            if visit is not None:
                rows.append(visit.finish(vm, fault is not None))
        if fault is not None:
            break
    status = "fault" if fault else "halt" if vm.halted else "more"
    return {"name": program.name, "unit": "statement", "status": status, "start": start,
            "rows": rows, "steps": vm.steps, "visits": visits,
            "next_statement": visits + 1 if status == "more" else None,
            "next_step": vm.steps + 1 if status == "more" else None,
            "output_count": vm.output_count, "last_output": vm.last_output, "fault": fault}


def _value(value: int | None) -> str:
    return "unset" if value is None else str(value)


def _details(row: dict) -> str:
    parts = []
    for change in row["writes"][:8]:
        before = _value(change["old"])
        after = _value(change["new"])
        times = f" ({change['count']} writes)" if change["count"] > 1 else ""
        parts.append(f"{change['name']}[{change['slot']}] {before} -> {after}{times}")
    if len(row["writes"]) > 8:
        parts.append(f"{len(row['writes']) - 8} more slots")
    for branch in row["branches"]:
        parts.append(f"test {branch['value']} -> pc={branch['next_pc']}")
    for call in row["calls"]:
        parts.append(f"call {call['name'] or 'SITE'}")
    for value in row["prints"]:
        parts.append(f"print {value}")
    for key, label in (("branch_count", "tests"), ("call_count", "calls"), ("print_count", "prints")):
        if row[key] > SAMPLES:
            parts.append(f"{row[key] - SAMPLES} more {label}")
    if row["assertions"]:
        parts.append(f"assertions passed {row['assertions']}")
    parts.append(f"peak stack {row['peak_stack']}")
    return "  |  ".join(parts)


def render_statements(report: dict) -> str:
    lines = [f"{display(report['name'])}  |  Statement visits and instruction ranges"]
    for row in report["rows"]:
        label = "Visit" if row["marked"] else "Entry"
        stop = "  partial" if row["partial"] else ""
        lines.append(f"{label} {row['visit']}  #{row['first_step']}..#{row['last_step']}  "
                     f"pc={row['pc']}  @{row['line']}:{row['column']}{stop}  {row['source']}".rstrip())
        lines.append("    " + _details(row))
    return _finish(lines, report, "next_statement")
