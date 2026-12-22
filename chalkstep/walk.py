"""Narrate a bounded page of actual, verified VM transitions."""
from __future__ import annotations

from .model import DEFAULT_LIMIT, ChalkError, Program, display
from .tracecheck import error_record, trace_record
from .vm import Machine, Trace

EXAMPLE = "print 7 - 2 * 3;\n"
MAX_ROWS = 256
_SYMBOL = {
    "ADD": "+", "SUB": "-", "MUL": "*", "DIV": "/", "MOD": "%",
    "EQ": "==", "NE": "!=", "LT": "<", "LE": "<=", "GT": ">", "GE": ">=",
}


def _note(event: Trace, program: Program, call: str | None) -> str:
    op, arg = event.op, event.arg
    before, after = event.before, event.after
    if op in _SYMBOL:
        return f"{before[-2]} {_SYMBOL[op]} {before[-1]} = {after[-1]}"
    if op == "PUSH":
        return f"Push {arg}"
    if op == "LOAD":
        return f"Read {program.slots[arg]} = {after[-1]}"
    if op == "INPUT":
        return f"Bind input {program.slots[arg]} = {event.write[2]}"
    if op in ("STORE", "CLEAR"):
        name = program.slots[arg]
        _, old, new = event.write
        if op == "CLEAR":
            return f"Clear slot {arg} ({name})"
        if old is None:
            return f"Set {name} = {new}"
        return f"Write {name} from {old} to {new}"
    if op == "JUMP":
        return f"Jump to pc {arg}"
    if op == "JZ":
        if before[-1] == 0:
            return f"Zero is false, jump to pc {arg}"
        return f"{before[-1]} is true, continue at pc {event.next_pc}"
    if op == "PRINT":
        return f"Print {event.printed}"
    if op == "ASSERT":
        return f"{before[-1]} passes the assertion"
    if op == "NEG":
        return f"-({before[-1]}) = {after[-1]}"
    if op == "NOT":
        return f"!({before[-1]}) = {after[-1]}"
    if op == "BOOL":
        return f"Normalize {before[-1]} to {after[-1]}"
    if op == "MARK":
        return "Start a statement"
    if op == "SITE":
        return f"Enter {call}" if call else "Reach a call marker"
    if op == "HALT":
        return "End the run"
    raise AssertionError("unnarrated opcode")


def _excerpt(program: Program, start: int, end: int) -> str:
    chunk = program.source[start:min(end, start + 64)]
    line = chunk.partition("\n")[0].rstrip("\r")
    return display(line) + ("..." if end - start > len(line) else "")


def walk(program: Program, *, inputs: dict[str, int] | None = None, start: int = 1,
         count: int = 20, limit: int = DEFAULT_LIMIT, output_limit: int | None = None) -> dict:
    """Re-execute a deterministic prefix and narrate at most count committed events.

    The instruction and output budgets include the skipped prefix. A fault reports
    the uncommitted instruction separately, without manufacturing a trace event.
    """
    if type(start) is not int or start < 1:
        raise ValueError("start must be a positive one-based step")
    if type(count) is not int or not 1 <= count <= MAX_ROWS:
        raise ValueError(f"count must be between 1 and {MAX_ROWS}")
    vm = Machine(program, limit=limit, inputs=inputs, output_limit=output_limit)
    rows = []
    fault = None
    try:
        if start > 1:
            vm.run_for(start - 1)
        while len(rows) < count and not vm.halted:
            frames = vm.frames
            name = None
            if frames:
                call = frames[-1].call
                name = program.source[call.start:call.end]
            event = vm.step()
            rows.append({
                **trace_record(event), "note": _note(event, program, name),
                "source": _excerpt(program, event.start, event.end), "function": name,
            })
    except ChalkError as exc:
        fault = _fault(vm, exc)
    status = "fault" if fault else "halt" if vm.halted else "more"
    return {
        "name": program.name, "status": status, "start": start, "rows": rows,
        "steps": vm.steps, "next_step": vm.steps + 1 if status == "more" else None,
        "output_count": vm.output_count, "last_output": vm.last_output, "fault": fault,
    }


def _fault(vm: Machine, exc: ChalkError) -> dict:
    site = vm.instruction
    return {
        **error_record(exc, vm.source_map, vm.program.name, calls=True)["error"],
        "step": vm.steps + 1, "pc": vm.pc, "op": site.op, "arg": site.arg,
        "stack": list(vm.stack), "source": _excerpt(vm.program, site.span.start, site.span.end),
    }


def _stack(values: list[int]) -> str:
    if len(values) <= 6:
        return str(values)
    tail = ", ".join(map(str, values[-5:]))
    return f"[... {len(values) - 5} more, {tail}]"


def render_walk(report: dict) -> str:
    lines = [f"{display(report['name'])}  |  Stack grows to the right"]
    for row in report["rows"]:
        op = row["op"]
        if row["arg"] is not None:
            op += f" {row['arg']}"
        where = f"@{row['line']}:{row['column']}"
        if row["function"]:
            where += f"  in {row['function']}"
        lines.append(f"#{row['step']}  pc={row['pc']}  {op}  {where}  {row['source']}".rstrip())
        lines.append(f"    {_stack(row['before'])} -> {_stack(row['after'])}    {row['note']}")
    return _finish(lines, report, "next_step")


def _finish(lines: list[str], report: dict, page_key: str) -> str:
    if fault := report["fault"]:
        lines.append(f"#{fault['step']}  pc={fault['pc']}  {fault['op']}  "
                     f"@{fault['line']}:{fault['column']}  {fault['source']}".rstrip())
        lines.append(f"    {_stack(fault['stack'])} unchanged    "
                     f"{fault['phase']}  {display(fault['message'])}")
        for item in fault.get("calls", ())[-12:]:
            call = item["call"]
            lines.append(f"    {item['name']}  called at {call['line']}:{call['column']}")
    footer = f"{report['status']}  steps={report['steps']}  prints={report['output_count']}"
    if report["output_count"]:
        footer += f"  last={report['last_output']}"
    if report[page_key] is not None:
        footer += f"  continue with --start {report[page_key]}"
    lines.append(footer)
    return "\n".join(lines)
