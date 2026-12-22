"""Conservative one-edit compiler hints. No guessed edit is executed."""
from __future__ import annotations

from dataclasses import dataclass, field

from .compiler import compile_source
from .model import MAX_SOURCE, ChalkError, SourceMap, Span
from .syntax import Expected, UnboundName


@dataclass(frozen=True, slots=True)
class Suggestion:
    """Replace the half-open range in the exact source that failed validation."""
    span: Span
    line: int
    column: int
    original: str
    replacement: str
    reason: str
    _source: str = field(repr=False, compare=False)

    def apply(self, source: str) -> str:
        """Splice into a string. Reject stale edits, including zero-width insertions."""
        if type(source) is not str:
            raise TypeError("source must be a string")
        start, end = self.span.start, self.span.end
        if source != self._source:
            raise ValueError("the edit no longer matches this source")
        return source[:start] + self.replacement + source[end:]

    def report(self) -> dict:
        return {"start": self.span.start, "end": self.span.end,
                "line": self.line, "column": self.column,
                "original": self.original, "replacement": self.replacement,
                "reason": self.reason}

    def render(self) -> str:
        action = (f"replace {self.original!r} with {self.replacement!r}"
                  if self.original else f"insert {self.replacement!r}")
        return f"  suggestion at {self.line}:{self.column}  {action}\n  {self.reason}"


def _neighbor(left: str, right: str) -> bool:
    """One insertion, deletion, substitution or adjacent swap, in linear time."""
    if abs(len(left) - len(right)) > 1 or left == right:
        return False
    if len(left) > len(right):
        left, right = right, left
    i = 0
    while i < len(left) and left[i] == right[i]:
        i += 1
    if len(left) < len(right):
        return left[i:] == right[i+1:]
    return (left[i+1:] == right[i+1:]
            or (i + 1 < len(left) and left[i:i+2] == right[i:i+2][::-1]
                and left[i+2:] == right[i+2:]))


def _candidate(source: str, error: ChalkError) -> tuple[Span, str, str] | None:
    span = error.span
    text = source[span.start:span.end]
    if isinstance(error, UnboundName):
        names = [name for name in error.names if _neighbor(text, name)]
        if len(names) == 1:
            return span, names[0], "Only one visible name is a single edit away."
    elif isinstance(error, Expected):
        if error.kind == "=" and error.got.kind == "==":
            return span, "=", "Use one equals sign to bind or assign a value."
        if error.got.kind == "=" and error.kind in (";", "{", ")", ":"):
            return span, "==", "Use two equals signs to compare values."
        if error.kind in (";", "}", ")", ":"):
            at = error.previous_end
            return Span(at, at), error.kind, "Complete the preceding statement or expression."
    elif error.phase == "lex" and text in ("&", "|"):
        return span, text * 2, "The short-circuit operator uses two characters."
    return None


def checked_edit(source: str, error: ChalkError, *, optimize: bool) -> Suggestion | None:
    """Validate at most one edit for an existing compiler diagnostic."""
    if len(source) > MAX_SOURCE:
        return None
    choice = _candidate(source, error)
    if choice is None:
        return None
    span, replacement, reason = choice
    line, column = SourceMap(source).location(span.start)
    hint = Suggestion(span, line, column, source[span.start:span.end], replacement, reason, source)
    try:
        compile_source(hint.apply(source), optimize=optimize)
    except ChalkError:
        return None
    return hint


def suggest(source: str, *, optimize: bool = False) -> Suggestion | None:
    """Return a single, statically checked edit or None. No guest code runs."""
    try:
        compile_source(source, optimize=optimize)
    except ChalkError as error:
        return checked_edit(source, error, optimize=optimize)
    return None
