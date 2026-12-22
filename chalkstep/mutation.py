"""Measure how well a lesson suite distinguishes isolated binary operator changes."""
from __future__ import annotations

from .batch import TOTAL_LIMIT, Batch
from .compiler import _lower
from .lessons import Case, case_difference, load_cases
from .model import (
    DEFAULT_LIMIT, ChalkError, OutputLimit, Program, SourceMap, Span, display, require_limit,
    require_output_limit,
)
from .syntax import Token, analyze

DEFAULT_MUTANTS = 64
MAX_MUTANTS = 128

# Each replacement preserves the expression's structural stack bound and code size.
_REPLACE = {
    "+": "-", "-": "+", "*": "/", "/": "*", "%": "/",
    "<": "<=", "<=": "<", ">": ">=", ">=": ">",
    "==": "!=", "!=": "==", "&&": "||", "||": "&&",
}


def _trial(program: Program, cases: tuple[Case, ...], mapping: SourceMap, limit: int,
           remaining: int, output_limit: int | None, *, baseline: bool) -> dict:
    """A later definite mismatch is sufficient even if a previous case timed out."""
    batch = Batch(program, limit=limit, total_limit=remaining, output_limit=output_limit)
    row = {"status": "passed" if baseline else "survived", "limited": 0}
    for case in cases:
        if not batch.remaining:
            row["status"] = "inconclusive"
            row.setdefault("interruption", {"case": case.name, "reason": "shared limit"})
            break
        result = error = None
        available = batch.remaining
        try:
            result = batch.execute(case.inputs)
        except ChalkError as exc:
            if exc.phase == "limit":
                reason = "shared limit" if available < limit else "per-run limit"
                if isinstance(exc, OutputLimit):
                    reason = "output limit"
                row["status"] = "inconclusive"
                row["limited"] += 1
                row.setdefault("interruption", {"case": case.name, "reason": reason})
                continue
            line, column = mapping.location(exc.span.start)
            error = {"phase": exc.phase, "message": exc.message, "line": line, "column": column}
        difference = case_difference(case, result, error)
        if difference:
            row.update(status="failed" if baseline else "detected",
                       case=case.name, difference=difference)
            break
    row.update(cases=batch.attempts, steps=remaining - batch.remaining)
    return row


class _Plan:
    """One resolved tree shared by the survey and any follow-up witness search."""

    def __init__(self, source: str, name: str):
        operators: list[Token] = []
        self.tree = analyze(source, binary_operators=operators)
        self.operators = sorted(operators, key=lambda token: token.span.start)
        self.program = _lower(self.tree, source, name, None)
        self.mapping = SourceMap(source)

    def variant(self, op: Token) -> Program:
        replacement = _REPLACE[op.kind]
        token = Token(replacement, replacement, op.span)
        return _lower(self.tree, self.program.source, self.program.name, None, operator=token)


def mutate(source: str, suite: str, name: str = "<input>", *, limit: int = DEFAULT_LIMIT,
           total_limit: int = TOTAL_LIMIT, output_limit: int | None = None,
           max_mutants: int = DEFAULT_MUTANTS) -> dict:
    """Run a verified baseline, then change one binary node at a time in source order.

    The text, source spans, grouping and bindings stay fixed. Every emitted variant
    is verified before use and exists only for its own trial.
    """
    plan = _Plan(source, name)
    return _survey(plan, suite, limit, total_limit, output_limit, max_mutants)


def _survey(plan: _Plan, suite: str, limit: int, total_limit: int,
            output_limit: int | None, max_mutants: int) -> dict:
    require_limit(limit)
    require_limit(total_limit)
    require_output_limit(output_limit)
    if type(max_mutants) is not int or not 1 <= max_mutants <= MAX_MUTANTS:
        raise ValueError(f"max_mutants must be an integer from 1 to {MAX_MUTANTS}")
    cases = load_cases(suite)
    if any(case.error and case.error["phase"] == "limit" for case in cases):
        raise ChalkError("suite", "mutation analysis requires tests without expected limits", Span(0, 0))
    operators, mapping = plan.operators, plan.mapping
    base = _trial(plan.program, cases, mapping, limit, total_limit, output_limit, baseline=True)
    spent = base["steps"]
    rows = []
    if base["status"] == "passed":
        for op in operators[:max_mutants]:
            if spent == total_limit:
                break
            replacement = _REPLACE[op.kind]
            variant = plan.variant(op)
            trial = _trial(variant, cases, mapping, limit, total_limit - spent, output_limit,
                           baseline=False)
            spent += trial["steps"]
            line, column = mapping.location(op.span.start)
            trial.update(line=line, column=column, start=op.span.start, end=op.span.end,
                         original=op.kind, replacement=replacement)
            rows.append(trial)

    summary = {"operators": len(operators), "tested": len(rows),
               "untested": len(operators) - len(rows), "steps": spent}
    for label in ("detected", "survived", "inconclusive"):
        summary[label] = sum(row["status"] == label for row in rows)
    if summary["untested"]:
        if base["status"] != "passed":
            summary["reason"] = "baseline"
        elif len(rows) == max_mutants:
            summary["reason"] = "operator cap"
        else:
            summary["reason"] = "shared limit"
    if base["status"] == "failed":
        status = "baseline-failed"
    elif base["status"] != "passed" or summary["untested"] or summary["inconclusive"]:
        status = "inconclusive"
    else:
        status = "complete"
    return {"status": status, "summary": summary, "baseline": base, "mutants": rows}


def render_mutations(report: dict) -> str:
    def detail(row):
        if "difference" in row:
            diff = row["difference"]
            return (f"  {display(row['case'])}  {diff['field']}  "
                    f"expected {diff['expected']!r}, got {diff['actual']!r}")
        if "interruption" in row:
            event = row["interruption"]
            return f"  {display(event['case'])}  {event['reason']}"
        return ""

    base, summary = report["baseline"], report["summary"]
    noun = "case" if base["cases"] == 1 else "cases"
    lines = [f"Baseline  {base['status']}  {base['cases']} {noun}" + detail(base)]
    for row in report["mutants"]:
        lines.append(f"{row['line']}:{row['column']}  {row['original']} -> {row['replacement']}"
                     f"  {row['status']}" + detail(row))
    lines.append(f"Detected {summary['detected']}  survived {summary['survived']}"
                 f"  inconclusive {summary['inconclusive']}  untested {summary['untested']}"
                 f"  steps {summary['steps']}")
    if "reason" in summary:
        lines.append(f"Untested operators due to {summary['reason']}")
    return "\n".join(lines)
