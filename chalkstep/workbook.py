"""Offline programming exercises stored beside the runtime package."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
import json

from .lessons import load_cases


@dataclass(frozen=True, slots=True)
class Lesson:
    id: str
    title: str
    prompt: str
    hints: tuple[str, ...]
    starter: str
    solution: str | None
    suite: str

    def describe(self, *, custom: bool = False) -> str:
        command = "learn --course COURSE" if custom else "learn"
        note = "Replace COURSE with your course filename.\n" if custom else ""
        return (f"{self.title}\n\n{self.prompt}\n\n{self.starter}\n"
                f"Use the same launcher with these arguments.\n{note}"
                f"Test the starter  {command} {self.id} --try\n"
                f"Try a hint  {command} {self.id} --hint 1\n"
                f"Save a copy  {command} {self.id} --init {self.id}.chalk\n"
                f"See case names  {command} {self.id} --list-cases\n"
                f"Check it  {command} {self.id} --check {self.id}.chalk")


@lru_cache(maxsize=1)
def workbook() -> tuple[Lesson, ...]:
    """Return the built-in catalog from source or a zip application."""
    resource = resources.files("chalkstep").joinpath("course.json")
    entries = json.loads(resource.read_text(encoding="utf-8"))
    lessons = []
    for row in entries:
        suite = json.dumps({"format": "chalkstep-tests/1", "cases": row.pop("cases")}, indent=2)
        load_cases(suite)
        row["hints"] = tuple(row["hints"])
        lessons.append(Lesson(**row, suite=suite + "\n"))
    return tuple(lessons)


def lesson(identifier: str, *, course: tuple[Lesson, ...] | None = None) -> Lesson:
    items = workbook() if course is None else course
    # Valid course IDs begin with a letter. Canonical one-based ordinals
    # cannot conflict and require no conversion of untrusted digit strings.
    for number, item in enumerate(items, 1):
        if identifier in (item.id, str(number)):
            return item
    raise ValueError("unknown exercise, use learn to list exercise IDs and numbers")
