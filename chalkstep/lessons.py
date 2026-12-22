"""Declarative, data-only test cases for student programs."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .batch import TOTAL_LIMIT, Batch
from .feedback import HISTORY, FeedbackProfile, render_feedback
from .format import strict_json
from .model import (
    DEFAULT_LIMIT, MAX_INT, MAX_SLOTS, MIN_INT, ChalkError, Program, SourceMap, Span, display,
)
from .profile import Profile

MAX_SUITE = 1024 * 1024
MAX_TESTS = 256
MAX_EXPECTED = 4096
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")


@dataclass(frozen=True, slots=True)
class Case:
    name: str
    inputs: dict[str, int]
    output: tuple[int, ...] | None
    bindings: dict[str, int]
    error: dict | None
    exact_bindings: bool = False


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise ChalkError("suite", message, Span(0, 0))


def _integer(value: object) -> bool:
    return type(value) is int and MIN_INT <= value <= MAX_INT


def _bindings(value: object) -> bool:
    return (type(value) is dict and len(value) <= MAX_SLOTS
            and all(_IDENTIFIER.fullmatch(k) and _integer(v) for k, v in value.items()))


def load_cases(text: str) -> tuple[Case, ...]:
    """Validate the complete lesson document before running its first case."""
    if type(text) is not str:
        raise TypeError("expected suite text")
    _require(len(text) <= MAX_SUITE and len(text.encode("utf-8", "surrogatepass")) <= MAX_SUITE,
             "suite exceeds 1 MiB")
    record = strict_json(text, "suite")
    _require(type(record) is dict and set(record) == {"format", "cases"}
             and record["format"] in ("chalkstep-tests/1", "chalkstep-tests/2"),
             "expected a chalkstep-tests/1 or chalkstep-tests/2 record")
    allowed = {"name", "inputs", "output", "bindings", "error"}
    if record["format"] == "chalkstep-tests/2":
        allowed.add("globals")
    rows = record["cases"]
    _require(type(rows) is list and 1 <= len(rows) <= MAX_TESTS,
             f"expected 1 to {MAX_TESTS} cases")
    cases, names = [], set()
    for index, row in enumerate(rows, 1):
        prefix = f"case {index}: "
        _require(type(row) is dict and "name" in row
                 and set(row) <= allowed,
                 prefix + "unknown fields or missing name")
        name = row["name"]
        _require(type(name) is str and name.isprintable() and 1 <= len(name) <= 96
                 and name.strip() == name and name not in names, prefix + "invalid or duplicate name")
        names.add(name)
        exact = "globals" in row
        _require(not exact or "bindings" not in row, prefix + "choose globals or bindings")
        inputs = row.get("inputs", {})
        bindings = row.get("globals" if exact else "bindings", {})
        _require(_bindings(inputs) and _bindings(bindings),
                 prefix + "expected identifier keys and signed integer values")
        _require(("output" in row) != ("error" in row), prefix + "give exactly one of output or error")
        if "error" in row:
            _require(not exact and "bindings" not in row, prefix + "a failure cannot have final bindings")
            error = row["error"]
            _require(type(error) is dict and set(error) <= {"phase", "message", "line", "column"}
                     and error.get("phase") in ("runtime", "input", "limit"),
                     prefix + "expected a runtime, input or limit error")
            if "message" in error:
                _require(type(error["message"]) is str and error["message"].isprintable()
                         and 1 <= len(error["message"]) <= 256, prefix + "invalid error message")
            for field in ("line", "column"):
                if field in error:
                    _require(_integer(error[field]) and error[field] > 0, prefix + f"invalid {field}")
            cases.append(Case(name, inputs, None, {}, error))
        else:
            output = row["output"]
            _require(type(output) is list and len(output) <= MAX_EXPECTED
                     and all(_integer(x) for x in output),
                     prefix + f"expected up to {MAX_EXPECTED} signed output integers")
            cases.append(Case(name, inputs, tuple(output), bindings, None, exact))
    return tuple(cases)


def output_difference(expected: tuple[int, ...], actual: tuple[int, ...], *,
                      complete: bool = True) -> dict | None:
    """A partial run may still produce the missing tail of the expected output."""
    shared = min(len(expected), len(actual))
    index = next((i for i in range(shared) if expected[i] != actual[i]), shared)
    if index < shared or len(actual) > len(expected) or (complete and len(actual) < len(expected)):
        return {"field": f"output[{index}]",
                "expected": expected[index] if index < len(expected) else "end",
                "actual": actual[index] if index < len(actual) else "end"}
    return None


def case_difference(case: Case, result, error: dict | None) -> dict | None:
    if case.error is not None:
        if error is None:
            return {"field": "error", "expected": case.error, "actual": "success"}
        for field, value in case.error.items():
            if error[field] != value:
                return {"field": f"error.{field}", "expected": value, "actual": error[field]}
        return None
    if error is not None:
        return {"field": "execution", "expected": "success", "actual": error}
    difference = output_difference(case.output, result.output)
    if difference:
        return difference
    if case.exact_bindings:
        for name in sorted(case.bindings.keys() | result.globals.keys()):
            expected = case.bindings.get(name, "absent")
            actual = result.globals.get(name, "absent")
            if actual != expected:
                return {"field": f"globals.{name}", "expected": expected, "actual": actual}
        return None
    for name, expected in case.bindings.items():
        if result.globals.get(name) != expected:
            return {"field": f"bindings.{name}", "expected": expected,
                    "actual": result.globals.get(name, "missing")}
    return None


def run_suite(program: Program, text: str, *, case: str | None = None,
              limit: int = DEFAULT_LIMIT, total_limit: int = TOTAL_LIMIT,
              output_limit: int | None = None, explain: bool = False) -> dict:
    """Run once, optionally capturing bounded evidence for each failed case."""
    if type(explain) is not bool:
        raise TypeError("explain must be a boolean")
    tests = load_cases(text)
    if case is not None:
        tests = tuple(item for item in tests if item.name == case)
        _require(bool(tests), "no case with that name")
    feedback = FeedbackProfile(program) if explain else None
    coverage = feedback if feedback is not None else Profile(program)
    batch = Batch(program, limit=limit, total_limit=total_limit, profile=coverage,
                  output_limit=output_limit, history=HISTORY if explain else 0)
    mapping = SourceMap(program.source)
    rows = []
    skipped = 0
    for test in tests:
        before = batch.remaining
        if not before:
            skipped += 1
            rows.append({"name": test.name, "status": "skipped", "steps": 0,
                         "reason": "shared instruction budget exhausted"})
            continue
        result = error = None
        if feedback is not None:
            feedback.begin(test.output)
        try:
            result = batch.execute(test.inputs)
        except ChalkError as exc:
            line, column = mapping.location(exc.span.start)
            error = {"phase": exc.phase, "message": exc.message, "line": line, "column": column}
        if error and error["phase"] == "limit" and before < limit and not batch.remaining:
            # Never give credit for an expected per-case timeout when the parent
            # budget forced a shorter run.
            difference = {"field": "budget", "expected": limit, "actual": before}
        else:
            difference = case_difference(test, result, error)
        row = {"name": test.name, "status": "fail" if difference else "pass",
               "steps": before - batch.remaining}
        if difference:
            row["difference"] = difference
            row["inputs"] = test.inputs
            if feedback is not None:
                row["explanation"] = feedback.explain(difference)
        if error:
            row["error"] = error
        rows.append(row)
    passed = sum(r["status"] == "pass" for r in rows)
    summary = {"total": len(rows), "passed": passed, "failed": len(rows) - passed - skipped,
               "skipped": skipped, "steps": total_limit - batch.remaining}
    return {"summary": summary, "cases": rows, "coverage": coverage.report()["summary"]}


def render_suite(report: dict) -> str:
    lines = []
    for row in report["cases"]:
        lines.append(f"{row['status'].upper():7} {display(row['name'])}  ({row['steps']} steps)")
        if "difference" in row:
            if row.get("inputs"):
                flags = " ".join(f"--input {key}={v}" for key, v in row["inputs"].items())
                lines.append("  Reproduce with " + flags)
            d = row["difference"]
            lines.append(f"  {d['field']}  expected {d['expected']!r}, got {d['actual']!r}")
        if "explanation" in row:
            lines.extend(render_feedback(row["explanation"]))
        if "reason" in row:
            lines.append("  " + row["reason"])
    s, c = report["summary"], report["coverage"]
    lines.append(f"{s['passed']}/{s['total']} passed, {s['failed']} failed, {s['skipped']} skipped")
    lines.append(f"Statements {c['statements_covered']}/{c['statements_total']}, "
                 f"branch outcomes {c['outcomes_covered']}/{c['outcomes_total']}")
    return "\n".join(lines)
