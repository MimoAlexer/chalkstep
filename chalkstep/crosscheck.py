"""Differential checks across independent evaluation and two saved VM programs."""
from __future__ import annotations

from .batch import TOTAL_LIMIT
from .binary import pack, unpack
from .compare import _difference
from .compiler import compare_optimization
from .domains import input_grid
from .format import dumps, loads
from .model import DEFAULT_LIMIT, ChalkError, OutputLimit, Result, SourceMap, display, require_limit
from .reference import _evaluate
from .syntax import analyze
from .tracecheck import error_record
from .vm import Machine


def _run(vm: Machine, inputs: dict[str, int], allowance: int) -> tuple[Result, ChalkError | None]:
    vm.restart(inputs=inputs, limit=allowance)
    try:
        return vm.run(), None
    except ChalkError as exc:
        return Result(vm.output, {}, vm.steps), exc.with_traceback(None)


def _disagreement(expected: Result, actual: Result,
                  expected_error: dict | None, actual_error: dict | None) -> dict | None:
    # Faults preserve the printed prefix but do not expose final globals. Local
    # scopes may still be active on the VM when the tree walker has unwound them.
    diff = _difference(expected, actual, expected_error is None and actual_error is None)
    if diff is not None:
        return {"field": diff["field"], "reference": diff["left"], "actual": diff["right"]}
    if expected_error != actual_error:
        return {"field": "error", "reference": expected_error, "actual": actual_error}
    return None


def crosscheck(source: str, domains: dict[str, tuple[int, int]], name: str = "<input>", *,
               limit: int = DEFAULT_LIMIT, total_limit: int = TOTAL_LIMIT,
               output_limit: int | None = None) -> dict:
    """Compare a complete bounded grid, stopping at a disagreement or incomplete run."""
    require_limit(limit)
    require_limit(total_limit)
    programs = compare_optimization(source, name)
    regular = loads(dumps(programs.original))
    optimized = unpack(pack(programs.optimized))
    if regular != programs.original or optimized != programs.optimized:
        raise RuntimeError("bytecode round trip changed a program")
    tree = analyze(source)
    source_map = SourceMap(source)
    base, names, ordered = input_grid(regular.inputs, domains)
    machines = {
        "vm": Machine(regular, inputs=base, output_limit=output_limit),
        "optimized": Machine(optimized, inputs=base, output_limit=output_limit),
    }
    work = {"reference": 0, "vm": 0, "optimized": 0, "total": 0}
    report = {"status": "agree", "cases": len(ordered), "matched": 0, "normal": 0,
              "faults": 0, "work": work, "first_fault": None}
    for coordinates in ordered:
        row = base | dict(zip(names, coordinates))
        for engine in ("reference", "vm", "optimized"):
            allowance = min(limit, total_limit - work["total"])
            if not allowance:
                return report | {"status": "inconclusive", "inputs": row,
                                 "engine": engine, "reason": "shared limit"}
            if engine == "reference":
                result, error = _evaluate(tree, row, allowance, output_limit)
            else:
                result, error = _run(machines[engine], row, allowance)
            work[engine] += result.steps
            work["total"] += result.steps
            if error is not None and error.phase == "limit":
                reason = "per-run limit" if allowance == limit else "shared limit"
                if isinstance(error, OutputLimit):
                    reason = "output limit"
                return report | {"status": "inconclusive", "inputs": row,
                                 "engine": engine, "reason": reason}
            fault = error_record(error, source_map, name, calls=True)["error"] if error is not None else None
            if engine == "reference":
                expected, expected_error = result, fault
            else:
                diff = _disagreement(expected, result, expected_error, fault)
                if diff is not None:
                    return report | {"status": "different", "inputs": row,
                                     "engine": engine, "difference": diff}
        report["matched"] += 1
        if expected_error is None:
            report["normal"] += 1
        else:
            report["faults"] += 1
            if report["first_fault"] is None:
                report["first_fault"] = {"inputs": row, "error": expected_error,
                                         "printed": len(expected.output)}
    return report


def render_crosscheck(report: dict) -> str:
    work = report["work"]
    lines = [f"{report['status']}  matched={report['matched']}/{report['cases']}"
             f"  normal={report['normal']}  matching faults={report['faults']}",
             f"tree visits={work['reference']}  VM steps={work['vm']}"
             f"  optimized steps={work['optimized']}  total={work['total']}"]
    if report["status"] == "inconclusive":
        lines.append(f"{report['engine']} reached the {report['reason']}")
    if report["status"] == "different":
        diff = report["difference"]
        lines.append(f"{report['engine']} differs at {diff['field']}")
        lines.append(display(f"  reference {diff['reference']}  actual {diff['actual']}"))
    if report["status"] == "agree" and report["first_fault"]:
        error = report["first_fault"]["error"]
        lines.append(f"First matching fault at {error['line']}:{error['column']}"
                     f"  {display(error['message'])}")
    case = report if report["status"] != "agree" else report["first_fault"]
    if case and case["inputs"]:
        lines.append("Reproduce with " + " ".join(f"--input {k}={v}" for k, v in case["inputs"].items()))
    return "\n".join(lines)
