"""Shared immutable bytecode records, diagnostics and value limits."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

MIN_INT = -(1 << 63)
MAX_INT = (1 << 63) - 1
MAX_SLOTS = 256
MAX_STACK = 256
MAX_SOURCE = 65_536
MAX_CODE = 65_536
MAX_DEPTH = 96
DEFAULT_LIMIT = 100_000
STOP_OPS = frozenset({"MARK", "SITE"})
KEYWORDS = frozenset({"let", "print", "assert", "if", "else", "while"})


@dataclass(frozen=True, slots=True)
class Span:
    """Half-open character offsets into the exact unnormalized source."""
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Instruction:
    op: str
    arg: int | None
    span: Span


@dataclass(frozen=True, slots=True)
class Frame:
    """A verified inlined call, from SITE through cleanup, with end excluded."""
    site: int
    end: int
    call: Span


@dataclass(frozen=True, slots=True)
class Program:
    source: str
    code: tuple[Instruction, ...]
    slots: tuple[str, ...]
    name: str = "<input>"
    frames: tuple[Frame, ...] = ()

    @property
    def inputs(self) -> tuple[str, ...]:
        """Required host names in instruction order for a verified program."""
        return tuple(self.slots[i.arg] for i in self.code if i.op == "INPUT")


@dataclass(frozen=True, slots=True)
class Result:
    output: tuple[int, ...]
    globals: dict[str, int]
    steps: int


class SourceMap:
    """One-based lines and columns. Newline is LF, tabs count as one column."""

    def __init__(self, source: str):
        self.source = source
        self.starts = [0] + [i + 1 for i, c in enumerate(source) if c == "\n"]

    def location(self, offset: int) -> tuple[int, int]:
        line = bisect_right(self.starts, offset)
        return line, offset - self.starts[line - 1] + 1

    def line(self, number: int) -> str:
        end = self.starts[number] - 1 if number < len(self.starts) else len(self.source)
        return self.source[self.starts[number - 1]:end].rstrip("\r")


def display(text: str) -> str:
    """Keep terminal control characters in source and labels inert."""
    return "".join(c if c.isprintable() else " " for c in text)


@dataclass(frozen=True, slots=True)
class Invocation:
    """A guest call and its declaration, independent of VM addresses."""
    name: str
    call: Span
    definition: Span

    def report(self, mapping: SourceMap) -> dict:
        def position(span: Span) -> dict:
            line, column = mapping.location(span.start)
            return {"start": span.start, "end": span.end, "line": line, "column": column}

        return {"name": self.name, "call": position(self.call),
                "definition": position(self.definition)}


def _restore_error(error_type, args):
    # Trusted Python workers already have the same classes. Constructor
    # arguments vary by diagnostic, while args contains its message only.
    return Exception.__new__(error_type, *args)


class ChalkError(Exception):
    """A source, execution or bytecode error, ready for display by an embedder."""

    source_map: SourceMap | None = None
    calls: tuple[Invocation, ...] = ()

    def __init__(self, phase: str, message: str, span: Span):
        super().__init__(message)
        self.phase, self.message, self.span = phase, message, span

    def __reduce__(self):
        """Preserve subtype details during host copies and worker transport."""
        return _restore_error, (type(self), self.args), vars(self)

    def render(self, source: str | SourceMap = "", name: str = "<input>") -> str:
        mapping = self.source_map or (source if isinstance(source, SourceMap) else SourceMap(source))
        source = mapping.source
        line, column = mapping.location(max(0, min(self.span.start, len(source))))
        heading = f"{display(name)}:{line}:{column}: {self.phase}: {display(self.message)}"
        if not source:
            return heading
        raw = mapping.line(line)
        i = column - 1
        start = max(0, i - 60)
        width = max(1, min(self.span.end - self.span.start, len(raw) - i, 60))
        prefix = "..." if start else ""
        excerpt = prefix + display(raw[start:i + 60])
        underline = " " * (len(prefix) + i - start) + "^" * width
        lines = [f"{heading}\n  {excerpt}\n  {underline}"]
        # Preserve the entry call and the immediate callers in deep chains.
        for i, invocation in enumerate(self.calls):
            if len(self.calls) > 12 and 2 <= i < len(self.calls) - 10:
                if i == 2:
                    lines.append(f"  ... {len(self.calls) - 12} more calls")
                continue
            row, col = mapping.location(invocation.call.start)
            start, offset = mapping.location(invocation.definition.start)
            lines.append(f"  {display(invocation.name)}  called at {row}:{col}  "
                         f"defined at {start}:{offset}")
        return "\n".join(lines)


class OutputLimit(ChalkError):
    """A refused PRINT. The operand remains on the VM stack."""
    def __init__(self, limit: int, span: Span):
        self.limit = limit
        super().__init__("limit", f"output limit {limit} reached", span)


def require_output_limit(limit: int | None) -> None:
    if limit is not None and (type(limit) is not int or limit < 0):
        raise ValueError("output_limit must be a nonnegative integer or None")


def require_limit(limit: int) -> None:
    if type(limit) is not int or limit < 1:
        raise ValueError("limit must be a positive integer")


def checked(value: int, span: Span) -> int:
    if not MIN_INT <= value <= MAX_INT:
        raise ChalkError("runtime", "signed 64-bit integer overflow", span)
    return value
