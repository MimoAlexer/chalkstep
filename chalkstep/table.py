"""A line-by-line trace table of read-only expressions on actual guest states."""
from __future__ import annotations

from .model import DEFAULT_LIMIT, ChalkError, Program, display
from .probe import Probe
from .vm import Machine
from .walk import MAX_ROWS, _excerpt, _fault, _finish

MAX_COLUMNS = 8


def _column(text: str, index: int, program: Program) -> Probe:
    try:
        return Probe(text, program.slots)
    except ChalkError as error:
        raise ValueError(f"expression {index + 1} at column {error.span.start + 1}: "
                         f"{error.message}") from None


def _sample(vm: Machine, hit: int, probes: list[Probe]) -> dict:
    values = []
    errors = []
    visible = vm.variables
    for i, probe in enumerate(probes):
        try:
            values.append(probe.read(visible))
        except ChalkError as error:
            values.append(None)
            errors.append({"index": i, "message": error.message,
                           "start": error.span.start, "end": error.span.end})
    ins = vm.instruction
    line, column = vm.source_map.location(ins.span.start)
    return {"hit": hit, "step": vm.steps + 1, "pc": vm.pc, "op": ins.op,
            "line": line, "column": column, "start": ins.span.start, "end": ins.span.end,
            "source": _excerpt(vm.program, ins.span.start, ins.span.end),
            "output_count": vm.output_count, "last_output": vm.last_output,
            "values": values, "errors": errors}


def trace_table(program: Program, line: int, expressions: tuple[str, ...] | list[str], *,
                inputs: dict[str, int] | None = None, start: int = 1, count: int = 20,
                limit: int = DEFAULT_LIMIT, output_limit: int | None = None) -> dict:
    """Sample just before each matching marker. Look ahead to the next real hit."""
    if type(start) is not int or start < 1:
        raise ValueError("start must be a positive one-based hit")
    if type(count) is not int or not 1 <= count <= MAX_ROWS:
        raise ValueError(f"count must be between 1 and {MAX_ROWS}")
    if type(expressions) not in (tuple, list) or not 1 <= len(expressions) <= MAX_COLUMNS:
        raise ValueError(f"--at requires 1 to {MAX_COLUMNS} expressions supplied with --value")
    vm = Machine(program, limit=limit, inputs=inputs, output_limit=output_limit)
    vm.add_breakpoint(line)
    probes = [_column(text, i, program) for i, text in enumerate(expressions)]
    rows = []
    hits = 0
    fault = None
    try:
        while vm.resume() == "breakpoint":
            hits += 1
            if len(rows) == count:
                break
            # Skipped and lookahead hits have no expression evaluation overhead.
            if hits >= start:
                rows.append(_sample(vm, hits, probes))
    except ChalkError as error:
        fault = _fault(vm, error)
    status = "fault" if fault else "halt" if vm.halted else "more"
    return {"name": program.name, "unit": "hit", "line": line,
            "expressions": list(expressions), "start": start, "status": status,
            "rows": rows, "hits": hits, "steps": vm.steps,
            "next_hit": hits if status == "more" else None,
            "next_step": vm.steps + 1 if status == "more" else None,
            "output_count": vm.output_count, "last_output": vm.last_output, "fault": fault}


def render_table(report: dict) -> str:
    """Keep the rows aligned even for long expressions and failed cells."""
    lines = [f"{display(report['name'])}  |  Before line {report['line']}"]
    headers = ["hit", "step", "pc", "col"]
    for i, text in enumerate(report["expressions"], 1):
        label = display(text)
        if len(label) > 18 or label in headers or not label.isascii():
            lines.append(f"  [{i}]  {label}")
            label = f"[{i}]"
        headers.append(label)
    matrix = [headers]
    for row in report["rows"]:
        fields = [str(row[key]) for key in ("hit", "step", "pc", "column")]
        matrix.append(fields + ["!" if n is None else str(n) for n in row["values"]])
    widths = [max(len(cell) for cell in col) for col in zip(*matrix)]
    for row in matrix:
        lines.append("  ".join(cell.rjust(width) for cell, width in zip(row, widths)))
    if not report["rows"]:
        lines.append("  No matching visits on this page.")
    for row in report["rows"]:
        for error in row["errors"]:
            lines.append(f"  ! hit {row['hit']}  expression {error['index'] + 1}  "
                         f"{display(error['message'])}")
    return _finish(lines, report, "next_hit")
