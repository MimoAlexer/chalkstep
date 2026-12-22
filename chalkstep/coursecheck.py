"""Explicit instructor checks for starter programs and optional worked solutions."""
from __future__ import annotations

from .batch import TOTAL_LIMIT
from .compiler import compile_source
from .course import dump_course, load_course
from .lessons import Case, load_cases, run_suite
from .model import (
    DEFAULT_LIMIT, ChalkError, Program, SourceMap, display, require_limit, require_output_limit,
)
from .workbook import Lesson, workbook


def _blank(status: str, count: int) -> dict:
    return {"status": status, "steps": 0, "passed": 0, "mismatches": 0,
            "input_mismatches": 0, "limited": 0,
            "skipped": count if status != "missing" else 0}


def _exercise(program: Program, item: Lesson, cases: tuple[Case, ...], *, starter: bool,
              limit: int, remaining: int, output_limit: int | None) -> dict:
    if not remaining:
        return _blank("inconclusive", len(cases)) | {"reason": "shared instruction budget exhausted"}
    result = run_suite(program, item.suite, limit=limit, total_limit=remaining,
                       output_limit=output_limit)
    summary = result["summary"]
    stage = _blank("pass", len(cases))
    stage.update(steps=summary["steps"], skipped=summary["skipped"], coverage=result["coverage"])
    bad_input = None
    for case, row in zip(cases, result["cases"], strict=True):
        expected_error = (case.error or {}).get("phase")
        observed_error = row.get("error", {}).get("phase")
        if row["status"] == "skipped":
            stage.setdefault("interrupted", case.name)
        elif observed_error == "limit" or expected_error == "limit":
            stage["limited"] += 1
            stage.setdefault("interrupted", case.name)
        elif row["status"] == "pass":
            stage["passed"] += 1
        elif observed_error == "input" or expected_error == "input":
            stage["input_mismatches"] += 1
            bad_input = bad_input or case.name
        else:
            stage["mismatches"] += 1
            stage.setdefault("first", {"case": case.name, "difference": row["difference"]})

    if bad_input is not None:
        stage.update(status="failed", reason=f"input diagnostic mismatch in {bad_input}")
    elif not starter and stage["mismatches"]:
        stage.update(status="failed", reason=f"wrong answer in {stage['first']['case']}")
    elif stage["limited"] or stage["skipped"]:
        stage.update(status="inconclusive", reason=f"limit or skipped case at {stage['interrupted']}")
    elif starter and not stage["mismatches"]:
        stage.update(status="failed", reason="starter already satisfies every case")
    return stage


def _check_lesson(item: Lesson, remaining: int, limit: int,
                  output_limit: int | None) -> dict:
    cases = load_cases(item.suite)
    report = {"id": item.id, "cases": len(cases), "steps": 0, "issues": []}
    programs = {}
    for role, text in (("starter", item.starter), ("solution", item.solution)):
        if text is None:
            report[role] = _blank("missing", len(cases))
            continue
        report[role] = _blank("skipped", len(cases))
        try:
            programs[role] = compile_source(text, f"{item.id}/{role}")
        except ChalkError as error:
            line, column = SourceMap(text).location(min(len(text), error.span.start))
            report[role].update(status="failed", error={"phase": error.phase, "message": error.message,
                                                        "line": line, "column": column})
            report["issues"].append(f"{role} {line}:{column}  {error.message}")
    if not any(case.output is not None for case in cases):
        report["issues"].append("include at least one expected successful run")
    starter = programs.get("starter")
    solution = programs.get("solution")
    if starter is not None and solution is not None and set(starter.inputs) != set(solution.inputs):
        report["issues"].append("starter and solution declare different inputs")
    if starter is not None:
        inputs = set(starter.inputs)
        for case in cases:
            expect_input_error = (case.error or {}).get("phase") == "input"
            if (set(case.inputs) != inputs) != expect_input_error:
                report["issues"].append(f"input names disagree with the expectation in {case.name}")
                break
    if report["issues"]:
        report["status"] = "failed"
        return report

    incomplete = False
    for role, program in programs.items():
        stage = _exercise(program, item, cases, starter=role == "starter", limit=limit,
                          remaining=remaining - report["steps"], output_limit=output_limit)
        report[role] = stage
        report["steps"] += stage["steps"]
        if "reason" in stage:
            report["issues"].append(f"{role}  {stage['reason']}")
        incomplete |= stage["status"] == "inconclusive"

    if any(report[role]["status"] == "failed" for role in programs):
        report["status"] = "failed"
    elif incomplete:
        report["status"] = "inconclusive"
    elif solution is None:
        report["status"] = "unverified"
        report["issues"].append("no worked solution supplied")
    else:
        report["status"] = "verified"
    return report


def check_course(items: tuple[Lesson, ...] | list[Lesson] | None = None, *,
                 limit: int = DEFAULT_LIMIT, total_limit: int = TOTAL_LIMIT,
                 output_limit: int | None = None) -> dict:
    """Compile each exercise, then charge all case attempts to one host budget."""
    require_limit(limit)
    require_limit(total_limit)
    require_output_limit(output_limit)
    # Check host-provided objects against the same size and shape limits as files.
    catalog = workbook() if items is None else load_course(dump_course(items))
    rows, spent = [], 0
    for item in catalog:
        row = _check_lesson(item, total_limit - spent, limit, output_limit)
        spent += row["steps"]
        rows.append(row)
    summary = {"lessons": len(rows), "cases": sum(r["cases"] for r in rows),
               "starter_mismatches": sum(r["starter"]["mismatches"] for r in rows),
               "solution_passes": sum(r["solution"]["passed"] for r in rows),
               "steps": spent, "remaining": total_limit - spent}
    priority = ("failed", "inconclusive", "unverified", "verified")
    for status in priority:
        summary[status] = sum(row["status"] == status for row in rows)
    overall = next(status for status in priority if summary[status])
    return {"status": overall, "summary": summary, "lessons": rows}


def render_check(report: dict) -> str:
    lines = []
    for item in report["lessons"]:
        correct = item["solution"]["passed"]
        solution = ("solution missing" if item["solution"]["status"] == "missing"
                    else f"solution {correct}/{item['cases']}")
        lines.append(f"{item['status'].upper()}  {item['id']}"
                     f"  starter mismatches {item['starter']['mismatches']}"
                     f"  {solution}  {item['steps']} steps")
        lines.extend(f"  {display(note)}" for note in item["issues"])
    s = report["summary"]
    lines.append(f"Verified {s['verified']}/{s['lessons']}  failed {s['failed']}"
                 f"  inconclusive {s['inconclusive']}  unverified {s['unverified']}"
                 f"  {s['steps']} steps")
    return "\n".join(lines)
