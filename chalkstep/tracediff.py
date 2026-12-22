"""Compare the effects of two runs in lockstep and retain bounded context."""
from __future__ import annotations

from collections import deque

from .model import DEFAULT_LIMIT, ChalkError, OutputLimit, Program, display
from .tracecheck import error_record, trace_record
from .vm import Machine

MAX_CONTEXT = 16


def _transition(vm: Machine) -> dict:
    try:
        event = vm.step()
    except ChalkError as exc:
        ins = vm.instruction
        return {
            "step": vm.steps + 1, "pc": vm.pc, "op": ins.op, "arg": ins.arg,
            "before": list(vm.stack),
            **error_record(exc, vm.source_map, vm.program.name),
            "limited": ("output limit" if isinstance(exc, OutputLimit) else
                        "instruction limit" if exc.phase == "limit" else None),
        }
    return trace_record(event)


def _fields(left: dict, right: dict, instructions: bool) -> list[str]:
    fields = ["pc", "op", "arg"] if instructions else []
    fields.append("before")
    if "error" in left or "error" in right:
        if "error" in left and "error" in right:
            changed = [f"error.{k}" for k in ("phase", "message")
                       if left["error"][k] != right["error"][k]]
        else:
            changed = ["termination"]
    else:
        fields.extend(["after", "write", "printed", "next_pc"])
        changed = []
    return [key for key in fields if left[key] != right[key]] + changed


def trace_diff(left: Program, right: Program, *, inputs: dict[str, int] | None = None,
               context: int = 3, instructions: bool = False, limit: int = DEFAULT_LIMIT,
               output_limit: int | None = None) -> dict:
    """Report the first unequal transition, including the most recent matching pairs.

    Both verified machines receive the same inputs and per-run budget. No lookahead
    is needed. The report stops at the first split, matching halt or matching fault.
    """
    if type(context) is not int or not 0 <= context <= MAX_CONTEXT:
        raise ValueError(f"context must be an integer from 0 to {MAX_CONTEXT}")
    if type(instructions) is not bool:
        raise TypeError("instructions must be a boolean")
    a = Machine(left, limit=limit, inputs=inputs, output_limit=output_limit)
    b = Machine(right, limit=limit, inputs=inputs, output_limit=output_limit)
    recent = deque(maxlen=context)
    mode = "instructions" if instructions else "effects"
    result = {"left_name": left.name, "right_name": right.name, "mode": mode}
    while True:
        step = a.steps + 1
        x, y = _transition(a), _transition(b)
        pair = {"left": x, "right": y}
        for side, row in pair.items():
            if row.get("limited"):
                return result | {"status": "inconclusive", "matched": step - 1, "step": step,
                                 "context": list(recent), "side": side, "reason": row["limited"],
                                 "current": pair}
        changed = _fields(x, y, instructions)
        if changed:
            return result | {"status": "different", "matched": step - 1, "step": step,
                             "context": list(recent), "fields": changed, "current": pair}
        if "error" in x or a.halted:
            termination = "fault" if "error" in x else "halt"
            return result | {"status": "agree", "matched": a.steps, "step": step,
                             "context": list(recent), "termination": termination, "current": pair}
        recent.append(pair)


def _describe(row: dict) -> str:
    op = row["op"] if row["arg"] is None else f"{row['op']} {row['arg']}"
    location = row.get("error", row)
    line = f"pc={row['pc']}  {op}  @{location['line']}:{location['column']}  {row['before']}"
    if "error" in row:
        return line + f"  {location['phase']}  {display(location['message'])}"
    line += f" -> {row['after']}"
    if row["write"] is not None:
        slot, old, new = row["write"]
        line += f"  slot {slot} {old} -> {new}"
    if row["printed"] is not None:
        line += f"  print={row['printed']}"
    return line + f"  next={row['next_pc']}"


def render_diff(report: dict) -> str:
    lines = [f"{report['status']}  {report['mode']}  matched={report['matched']}"
             f"  step={report['step']}"]
    if report["status"] == "agree":
        lines[0] += f"  {report['termination']}"
    elif report["status"] == "inconclusive":
        lines.append(f"{report['side']} reached the {report['reason']}")
    else:
        lines.append("Changed fields  " + ", ".join(report["fields"]))
    for pair in report["context"]:
        left, right = pair["left"], pair["right"]
        lines.append(f"  #{left['step']}  {left['op']} | {right['op']}  stack={left['after']}")
    for side in ("left", "right"):
        name = display(report[side + "_name"])
        lines.append(f"{side}  {name}")
        lines.append("    " + _describe(report["current"][side]))
    return "\n".join(lines)
