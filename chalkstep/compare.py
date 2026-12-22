"""Find a minimal input that distinguishes two programs on a finite domain."""
from __future__ import annotations

from .batch import TOTAL_LIMIT
from .domains import input_grid
from .model import (
    DEFAULT_LIMIT, ChalkError, OutputLimit, Program, Result, display, require_limit,
)
from .record import witness_suite
from .tracecheck import error_record
from .verify import verify
from .vm import Machine

def _difference(left: Result | dict, right: Result | dict, include_globals: bool) -> dict | None:
    if isinstance(left, dict) or isinstance(right, dict):
        if (isinstance(left, dict) and isinstance(right, dict)
                and (left["phase"], left["message"]) == (right["phase"], right["message"])):
            return None
        return {"field": "error", "left": left if isinstance(left, dict) else "success",
                "right": right if isinstance(right, dict) else "success"}
    if left.output != right.output:
        i = next((i for i, pair in enumerate(zip(left.output, right.output))
                  if pair[0] != pair[1]), min(len(left.output), len(right.output)))
        return {"field": f"output[{i}]",
                "left": left.output[i] if i < len(left.output) else "end",
                "right": right.output[i] if i < len(right.output) else "end"}
    if include_globals:
        for name in sorted(left.globals.keys() | right.globals.keys()):
            a, b = left.globals.get(name, "absent"), right.globals.get(name, "absent")
            if a != b:
                return {"field": f"globals.{name}", "left": a, "right": b}
    return None


def compare_programs(left: Program, right: Program, domains: dict[str, tuple[int, int]],
                     *, include_globals: bool = False, capture: bool = False,
                     limit: int = DEFAULT_LIMIT, total_limit: int = TOTAL_LIMIT,
                     output_limit: int | None = None) -> dict:
    """Exhaust the domain or report the first disagreement or incomplete pair."""
    require_limit(limit)
    require_limit(total_limit)
    if type(include_globals) is not bool:
        raise TypeError("include_globals must be a boolean")
    if type(capture) is not bool:
        raise TypeError("capture must be a boolean")
    verify(left)
    verify(right)
    if set(left.inputs) != set(right.inputs):
        raise ValueError("programs must declare the same input names")
    base, names, ordered = input_grid(left.inputs, domains)
    machines = (Machine(left, inputs=base, output_limit=output_limit),
                Machine(right, inputs=base, output_limit=output_limit))
    spent = 0
    for index, values in enumerate(ordered):
        row = base | dict(zip(names, values))
        outcomes = []
        for side, vm in zip(("left", "right"), machines):
            allowance = min(limit, total_limit - spent)
            incomplete = allowance == 0
            reason = "per-run limit" if allowance == limit else "shared limit"
            if allowance:
                vm.restart(inputs=row, limit=allowance)
                try:
                    outcomes.append(vm.run())
                except OutputLimit:
                    incomplete = True
                    reason = "output limit"
                except ChalkError as error:
                    if error.phase == "limit":
                        incomplete = True
                    else:
                        outcomes.append(error_record(error, vm.source_map, vm.program.name)["error"])
                spent += vm.steps
            if incomplete:
                return {"status": "inconclusive", "cases": len(ordered), "compared": index,
                        "steps": spent, "inputs": row, "side": side, "reason": reason}

        difference = _difference(*outcomes, include_globals)
        if difference is not None:
            report = {"status": "different", "cases": len(ordered), "compared": index + 1,
                      "steps": spent, "inputs": row, "difference": difference}
            if capture:
                report["suite"] = witness_suite(row, outcomes[0], include_globals)
            return report
    return {"status": "agree", "cases": len(ordered), "compared": len(ordered), "steps": spent}


def render_comparison(report: dict) -> str:
    lines = [f"{report['status']}  pairs={report['compared']}/{report['cases']}"
             f"  steps={report['steps']}"]
    if report.get("inputs"):
        flags = " ".join(f"--input {k}={v}" for k, v in report["inputs"].items())
        lines.append("Reproduce with " + flags)
    if "difference" in report:
        def show(value):
            if isinstance(value, dict):
                return (f"{value['phase']} at {value['line']}:{value['column']}  "
                        f"{display(value['message'])}")
            return str(value)

        item = report["difference"]
        lines.append(f"{item['field']}  left {show(item['left'])}  right {show(item['right'])}")
    if "saved_case" in report:
        lines.append("Saved the left result in " + display(report["saved_case"]))
    if report["status"] == "inconclusive":
        lines.append(f"{report['side']} program reached the {report['reason']}")
    return "\n".join(lines)
