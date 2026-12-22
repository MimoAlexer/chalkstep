"""Check a proposed invariant on actual line visits over a bounded input grid."""
from __future__ import annotations

from .batch import TOTAL_LIMIT
from .domains import input_grid
from .model import DEFAULT_LIMIT, ChalkError, Program, display, require_limit
from .session import save_session
from .table import _column
from .verify import verify
from .vm import Machine
from .walk import _excerpt, _fault

DEFAULT_CHECKS = 10_000
MAX_CHECKS = 65_536


def _witness(vm: Machine, hit: int) -> dict:
    ins = vm.instruction
    line, column = vm.source_map.location(ins.span.start)
    return {"inputs": vm.inputs, "variables": vm.variables, "hit": hit,
            "step": vm.steps + 1, "pc": vm.pc, "line": line, "column": column,
            "op": ins.op, "source": _excerpt(vm.program, ins.span.start, ins.span.end),
            "output_count": vm.output_count, "last_output": vm.last_output}


def check_invariant(program: Program, line: int, expression: str,
                    domains: dict[str, tuple[int, int]], *, limit: int = DEFAULT_LIMIT,
                    total_limit: int = TOTAL_LIMIT, output_limit: int | None = None,
                    max_checks: int = DEFAULT_CHECKS, session: bool = False) -> dict:
    """Stop on the first false, undefined or incomplete check. No source rewrites."""
    require_limit(limit)
    require_limit(total_limit)
    if type(max_checks) is not int or not 1 <= max_checks <= MAX_CHECKS:
        raise ValueError(f"max_checks must be between 1 and {MAX_CHECKS}")
    if type(session) is not bool:
        raise TypeError("session must be a boolean")
    verify(program)
    base, names, ordered = input_grid(program.inputs, domains)
    vm = Machine(program, inputs=base, output_limit=output_limit, history=4096 if session else 0)
    vm.add_breakpoint(line)
    predicate = _column(expression, 0, program)
    report = {
        "name": program.name, "line": line, "expression": expression,
        "cases": len(ordered), "completed": 0, "observed_cases": 0, "checks": 0,
        "steps": 0, "witness": None, "fault": None, "reason": None,
    }

    def stop(status: str, reason: str, hit: int) -> dict:
        report.update(status=status, reason=reason, witness=_witness(vm, hit))
        report["steps"] += vm.steps
        if session and status != "inconclusive":
            report["session"] = save_session(vm)
        return report

    for coordinates in ordered:
        inputs = base | dict(zip(names, coordinates))
        allowance = min(limit, total_limit - report["steps"])
        if not allowance:
            return report | {"status": "inconclusive", "reason": "shared step limit",
                             "pending_inputs": inputs}
        vm.restart(inputs=inputs, limit=allowance)
        hit = 0
        try:
            while vm.resume() == "breakpoint":
                hit += 1
                if hit == 1:
                    report["observed_cases"] += 1
                if report["checks"] == max_checks:
                    return stop("inconclusive", "predicate check limit", hit)
                report["checks"] += 1
                try:
                    value = predicate.read(vm.variables)
                except ChalkError as error:
                    report["expression_error"] = {"message": error.message,
                                                  "start": error.span.start, "end": error.span.end}
                    return stop("undefined", error.message, hit)
                if value == 0:
                    return stop("counterexample", "expression evaluated to zero", hit)
        except ChalkError as error:
            report["fault"] = _fault(vm, error)
            if error.phase == "limit":
                reason = (error.message if vm.spent < allowance
                          else "shared step limit" if allowance < limit else "per-run step limit")
                return stop("inconclusive", reason, hit)
            return stop("fault", error.message, hit)
        report["steps"] += vm.steps
        report["completed"] += 1

    if not report["checks"]:
        return report | {"status": "unreached", "reason": "no visits to this line"}
    return report | {"status": "holds"}


def render_invariant(report: dict) -> str:
    lines = [f"{report['status']}  completed={report['completed']}/{report['cases']}  "
             f"reached={report['observed_cases']}  checks={report['checks']}  steps={report['steps']}",
             f"Before line {report['line']}  {display(report['expression'])}"]
    if report["reason"]:
        lines.append(display(report["reason"]))
    state = report["witness"]
    if state:
        lines.append(f"  hit={state['hit']}  #{state['step']}  pc={state['pc']}  "
                     f"@{state['line']}:{state['column']}  {state['source']}")
        lines.append(f"  names={state['variables']}")
        flags = " ".join(f"--input {k}={v}" for k, v in state["inputs"].items())
        lines.append(f"  debug with --start-step {state['step']} {flags}".rstrip())
    if "saved" in report:
        lines.append(f"  saved session  {display(report['saved'])}")
    return "\n".join(lines)
