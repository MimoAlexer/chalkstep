"""Offline grading of a learner's answers to one whole course."""
from __future__ import annotations

import os
from pathlib import Path
import re
import stat

from .batch import TOTAL_LIMIT
from .compiler import compile_source
from .course import dump_course, load_course
from .lessons import load_cases, run_suite
from .model import (
    DEFAULT_LIMIT, MAX_SOURCE, ChalkError, SourceMap, display, require_limit, require_output_limit,
)
from .tracecheck import error_record
from .workbook import Lesson, workbook


def _files(directory: Path, items: tuple[Lesson, ...]) -> list[tuple[Lesson, Path]]:
    result = []
    for item in items:
        # Course IDs are already validated, but filenames must also avoid
        # reserved device names on Windows, even with an extension.
        if (not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", item.id)
                or re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", item.id)):
            raise ValueError("exercise ID cannot be used as a portable filename")
        result.append((item, directory / (item.id + ".chalk")))
    return result


def write_starters(directory: Path, items: tuple[Lesson, ...]) -> None:
    """Require a new directory and exclusive creation of each file."""
    paths = _files(directory, items)
    directory.mkdir()
    for item, path in paths:
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(item.starter)


def read_answers(directory: Path, items: tuple[Lesson, ...]) -> dict[str, str]:
    """Read only the named regular files in a caller-selected local directory."""
    if not stat.S_ISDIR(directory.lstat().st_mode):
        raise ValueError("progress requires a directory, links are not accepted")
    answers = {}
    for item, path in _files(directory, items):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"{path.name} must be a regular file, links are not accepted")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        flags |= getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ValueError(f"{path.name} changed while opening it")
            raw = stream.read(4 * MAX_SOURCE + 1)
        if len(raw) > 4 * MAX_SOURCE:
            raise ValueError(f"{path.name} exceeds the UTF-8 byte limit")
        try:
            answers[item.id] = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError(f"{path.name} must contain UTF-8 text") from None
    return answers


def course_progress(answers: dict[str, str], *, course: tuple[Lesson, ...] | None = None,
                    limit: int = DEFAULT_LIMIT, total_limit: int = TOTAL_LIMIT,
                    output_limit: int | None = None) -> dict:
    """Grade an explicit ID-to-source mapping without accessing the filesystem."""
    require_limit(limit)
    require_limit(total_limit)
    require_output_limit(output_limit)
    items = workbook() if course is None else load_course(dump_course(course, include_solutions=False))
    if (type(answers) is not dict or not all(type(k) is str and type(v) is str
                                             for k, v in answers.items())):
        raise TypeError("answers must map exercise IDs to source strings")
    if answers.keys() - {item.id for item in items}:
        raise ValueError("answer for an unknown exercise ID")
    remaining = total_limit
    rows = []
    for item in items:
        count = len(load_cases(item.suite))
        row = {"id": item.id, "title": item.title, "file": item.id + ".chalk",
               "cases": count, "steps": 0, "passed": 0}
        rows.append(row)
        if item.id not in answers:
            row["status"] = "missing"
            continue
        if not remaining:
            row["status"] = "inconclusive"
            continue
        source = answers[item.id]
        try:
            program = compile_source(source, row["file"])
        except ChalkError as error:
            row["status"] = "invalid"
            row.update(error_record(error, SourceMap(source[:MAX_SOURCE]), row["file"]))
            continue
        report = run_suite(program, item.suite, limit=limit, total_limit=remaining,
                           output_limit=output_limit)
        summary = report["summary"]
        row.update(steps=summary["steps"], passed=summary["passed"])
        remaining -= row["steps"]
        failure = next((case for case in report["cases"] if case["status"] == "fail"
                        and case["difference"]["field"] != "budget"), None)
        if failure is not None:
            row.update(status="failed", first=failure)
        else:
            row["status"] = "solved" if row["passed"] == count else "inconclusive"

    summary = {key: sum(r["status"] == key for r in rows)
               for key in ("solved", "failed", "invalid", "missing", "inconclusive")}
    summary.update(total=len(items), cases=sum(r["cases"] for r in rows),
                   passed=sum(r["passed"] for r in rows), steps=total_limit - remaining)
    status = ("solved" if summary["solved"] == len(rows) else
              "failed" if summary["failed"] or summary["invalid"] else "incomplete")
    return {"status": status, "summary": summary, "lessons": rows}


def render_progress(report: dict) -> str:
    lines = []
    for row in report["lessons"]:
        lines.append(f"{row['status'].upper():12}  {row['file']:<22}  "
                     f"{row['passed']}/{row['cases']} cases  {row['steps']} steps")
        if "error" in row:
            e = row["error"]
            lines.append(f"  {e['line']}:{e['column']}  {e['phase']}  {display(e['message'])}")
        if "first" in row:
            failure = row["first"]
            diff = failure["difference"]
            lines.append(f"  {display(failure['name'])}  {diff['field']}  "
                         f"expected {diff['expected']!r}, got {diff['actual']!r}")
    s = report["summary"]
    lines.append(f"{s['solved']}/{s['total']} solved  |  {s['passed']}/{s['cases']} cases passed  "
                 f"|  {s['steps']} steps")
    if s["inconclusive"]:
        lines.append("The shared instruction budget ended before all checks finished.")
    return "\n".join(lines)
