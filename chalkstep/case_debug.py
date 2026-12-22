"""Check a partial execution against one lesson case without replaying it."""
from __future__ import annotations

from dataclasses import dataclass

from .lessons import Case, case_difference, output_difference
from .model import ChalkError, OutputLimit, Result, SourceMap, display
from .vm import Machine


@dataclass(frozen=True, slots=True)
class Assessment:
    status: str
    detail: str

    @property
    def exit_code(self) -> int:
        return {"pass": 0, "fail": 1, "pending": 3, "inconclusive": 3}[self.status]

    def render(self, case: Case) -> str:
        return f"{self.status.upper()}  {display(case.name)}  {self.detail}"


def _failure(diff: dict) -> Assessment:
    message = f"{diff['field']}  expected {diff['expected']!r}, got {diff['actual']!r}"
    return Assessment("fail", message)


def assess_fault(case: Case, fault: ChalkError, source: SourceMap) -> Assessment:
    """Input validation failures happen before a machine can be started."""
    line, column = source.location(fault.span.start)
    error = {"phase": fault.phase, "message": fault.message, "line": line, "column": column}
    diff = case_difference(case, None, error)
    return _failure(diff) if diff else Assessment("pass", f"expected {fault.phase} error")


def assess(case: Case, machine: Machine, fault: ChalkError | None = None) -> Assessment:
    """Compute a verdict from the current state, including after a rewind."""
    if machine.inputs != case.inputs:
        raise ValueError("case inputs do not match the machine")
    if fault is not None:
        if fault.phase == "limit" and not isinstance(fault, OutputLimit) and machine.steps < machine.spent:
            # An undo consumes budget without extending the current execution.
            # This timeout cannot establish how the uninterrupted run ends.
            # A mismatched PRINT is conclusive even if later work ran out of time.
            if case.output is not None:
                diff = output_difference(case.output, machine.output, complete=False)
                if diff:
                    return _failure(diff)
            return Assessment("inconclusive", "limit after a rewind, use restart")
        return assess_fault(case, fault, machine.source_map)

    output = machine.output
    if machine.halted:
        diff = case_difference(case, Result(output, machine.variables, machine.steps), None)
        return _failure(diff) if diff else Assessment("pass", "all expectations met")
    if case.error:
        return Assessment("pending", f"waiting for {case.error['phase']} error")
    diff = output_difference(case.output, output, complete=False)
    if diff:
        return _failure(diff)
    index = len(output)
    if index == len(case.output):
        return Assessment("pending", "output complete, waiting for halt")
    return Assessment("pending", f"next output[{index}] = {case.output[index]}")


def match_case(machine: Machine, case: Case) -> str:
    """Stop on a wrong PRINT, before executing a subsequent instruction.

    Expected faults ignore preliminary output, just as the test runner does.
    Unchanged prefixes are scanned once per request. A new PRINT costs one
    comparison and no copy of the accumulated output.
    """
    if machine.inputs != case.inputs:
        raise ValueError("case inputs do not match the machine")
    if case.error:
        return machine.resume()
    prior = machine.output
    if output_difference(case.output, prior, complete=False):
        return "mismatch"
    index = len(prior)
    while (reason := machine.run_to_output()) == "output":
        if index >= len(case.output) or case.output[index] != machine.last_output:
            return "mismatch"
        index += 1
    return reason
