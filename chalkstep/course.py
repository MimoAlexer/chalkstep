"""Self-contained classroom files. Loading validates data without running programs."""
from __future__ import annotations

import json
import re

from .format import strict_json
from .lessons import load_cases
from .model import MAX_SOURCE, ChalkError, Span
from .workbook import Lesson

MAX_COURSE = 1024 * 1024
MAX_LESSONS = 32
MAX_COURSE_CASES = 512
FORMAT = "chalkstep-course/1"
_FIELDS = {"id", "title", "prompt", "hints", "starter", "suite"}


def _require(valid: bool, message: str) -> None:
    if not valid:
        raise ChalkError("course", message, Span(0, 0))


def _line(value: object, size: int) -> bool:
    return (type(value) is str and 0 < len(value) <= size and value.isprintable()
            and bool(value.strip()))


def _program(value: object) -> bool:
    # Source is also shown directly in the terminal, including comments.
    return (type(value) is str and len(value) <= MAX_SOURCE
            and all(c.isprintable() or c in "\n\t" for c in value.replace("\r\n", "\n")))


def _json(value: object) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError):
        raise ChalkError("course", "invalid JSON data in course", Span(0, 0)) from None


def load_course(text: str) -> tuple[Lesson, ...]:
    """Read a bounded, versioned catalog. There are no path references."""
    if type(text) is not str:
        raise TypeError("expected course text")
    _require(len(text) <= MAX_COURSE and len(text.encode("utf-8", "surrogatepass")) <= MAX_COURSE,
             "course exceeds 1 MiB")
    data = strict_json(text, "course")
    _require(type(data) is dict and set(data) == {"format", "lessons"} and data["format"] == FORMAT,
             f"expected a {FORMAT} document")
    rows = data["lessons"]
    _require(type(rows) is list and 1 <= len(rows) <= MAX_LESSONS,
             f"expected 1 to {MAX_LESSONS} lessons")
    items, seen = [], set()
    total = 0
    for number, row in enumerate(rows, 1):
        prefix = f"lesson {number}  "
        _require(type(row) is dict and set(row) in (_FIELDS, _FIELDS | {"solution"}),
                 prefix + "unknown or missing fields")
        key = row["id"]
        _require(type(key) is str and len(key) <= 32
                 and bool(re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", key)) and key not in seen,
                 prefix + "invalid or duplicate exercise ID")
        seen.add(key)
        _require(_line(row["title"], 120) and _line(row["prompt"], 4096),
                 prefix + "expected a printable title and prompt")
        hints = row["hints"]
        _require(type(hints) is list and len(hints) == 2 and all(_line(h, 512) for h in hints),
                 prefix + "expected two printable hints")
        _require(_program(row["starter"]) and ("solution" not in row or _program(row["solution"])),
                 prefix + "invalid or oversized starter or solution")
        _require(type(row["suite"]) is dict, prefix + "expected an inline test suite")
        suite = _json(row["suite"]) + "\n"
        try:
            total += len(load_cases(suite))
        except ChalkError as error:
            raise ChalkError("course", prefix + error.message, Span(0, 0)) from None
        _require(total <= MAX_COURSE_CASES, f"course exceeds {MAX_COURSE_CASES} cases")
        items.append(Lesson(key, row["title"], row["prompt"], tuple(hints), row["starter"],
                            row.get("solution"), suite))
    return tuple(items)


def dump_course(items: tuple[Lesson, ...] | list[Lesson], *, include_solutions: bool = True) -> str:
    """Write canonical UTF-8 JSON text. Recheck even host-constructed lessons."""
    if type(include_solutions) is not bool:
        raise TypeError("include_solutions must be a boolean")
    if type(items) not in (tuple, list) or not all(type(item) is Lesson for item in items):
        raise TypeError("expected a list or tuple of lessons")
    _require(1 <= len(items) <= MAX_LESSONS, f"expected 1 to {MAX_LESSONS} lessons")
    rows = []
    size = 0
    for number, item in enumerate(items, 1):
        if type(item.suite) is not str or len(item.suite) > MAX_COURSE:
            raise ChalkError("course", f"lesson {number}  invalid or oversized suite", Span(0, 0))
        data = {"id": item.id, "title": item.title, "prompt": item.prompt, "hints": item.hints,
                "starter": item.starter, "suite": strict_json(item.suite, "course")}
        if include_solutions and item.solution is not None:
            data["solution"] = item.solution
        encoded = _json(data)
        size += len(encoded.encode("utf-8", "surrogatepass"))
        _require(size <= MAX_COURSE, "course exceeds 1 MiB")
        rows.append(encoded)
    text = '{"format":"' + FORMAT + '","lessons":[\n' + ",\n".join(rows) + "\n]}\n"
    load_course(text)
    return text
