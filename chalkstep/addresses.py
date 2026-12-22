"""Map one source character back to verified instructions and inline call sites."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .model import STOP_OPS, ChalkError, Program, SourceMap, Span
from .verify import verify


@dataclass(frozen=True, slots=True)
class Address:
    pc: int
    op: str
    arg: int | None
    span: Span
    line: int
    column: int
    height: int
    frame: int | None


@dataclass(frozen=True, slots=True)
class CallSite:
    site: int
    end: int
    name: str
    span: Span
    line: int
    column: int
    parent: int | None


@dataclass(frozen=True, slots=True)
class Location:
    line: int
    column: int
    offset: int
    instructions: tuple[Address, ...]
    markers: tuple[Address, ...]
    calls: tuple[int, ...]
    frames: tuple[CallSite, ...]

    def report(self) -> dict:
        """Return detached rows. Frame links are site IDs, keeping the table flat."""
        return {
            "line": self.line, "column": self.column, "offset": self.offset,
            "instructions": [asdict(row) for row in self.instructions],
            "markers": [asdict(row) for row in self.markers],
            "calls": list(self.calls), "frames": [asdict(row) for row in self.frames],
        }

    def render(self) -> str:
        lines = [f"{self.line}:{self.column}  offset {self.offset}"]
        if not (self.instructions or self.markers or self.calls):
            return lines[0] + "  no mapped instructions or calls"
        for title, rows in (("instructions", self.instructions), ("markers", self.markers)):
            if rows:
                lines.append(title)
            for row in rows:
                op = row.op if row.arg is None else f"{row.op} {row.arg}"
                frame = "" if row.frame is None else f"  frame={row.frame}"
                lines.append(f"  pc={row.pc}  {op}  stack={row.height}{frame}"
                             f"  @{row.line}:{row.column}  [{row.span.start},{row.span.end})")
        if self.calls:
            lines.append("call targets  " + ", ".join(f"pc={pc}" for pc in self.calls))
        if self.frames:
            lines.append("frames")
        for frame in self.frames:
            parent = "" if frame.parent is None else f"  parent={frame.parent}"
            lines.append(f"  [{frame.site},{frame.end})  {frame.name}"
                         f"  called at {frame.line}:{frame.column}{parent}")
        return "\n".join(lines)


class AddressMap:
    """One reusable interval index. No source parsing, evaluation or span expansion."""

    def __init__(self, program: Program):
        self._heights = verify(program).heights
        self._source = SourceMap(program.source)
        self._code = program.code
        self._owners: list[int | None] = []
        self._frames: dict[int, CallSite] = {}
        active: list[CallSite] = []
        entries = []
        for pc, instruction in enumerate(program.code):
            while active and active[-1].end == pc:
                active.pop()
            if instruction.op == "SITE" and program.frames:
                # Verification guarantees a frame for every SITE, in code order.
                frame = program.frames[len(self._frames)]
                call = frame.call
                name = program.source[call.start:call.end]
                row = CallSite(pc, frame.end, name, call, *self._source.location(call.start),
                               active[-1].site if active else None)
                self._frames[pc] = row
                active.append(row)
                entries.append((call.start, call.end, pc, True))
            self._owners.append(active[-1].site if active else None)
            span = instruction.span
            # A zero-width anchor (such as the compiler's HALT) matches one cursor.
            entries.append((span.start, max(span.start + 1, span.end), pc, False))

        # Sorted by start, with the greatest exclusive end in each balanced subtree
        # stored at its midpoint. Broad enclosing MARKs cost one entry each.
        self._entries = sorted(entries)
        self._maximum = [0] * len(entries)

        def index(low: int, high: int) -> int:
            if low == high:
                return 0
            mid = (low + high) // 2
            last = max(self._entries[mid][1], index(low, mid), index(mid + 1, high))
            self._maximum[mid] = last
            return last

        index(0, len(entries))

    def _offset(self, line: int, column: int) -> int:
        if any(type(n) is not int or n < 1 for n in (line, column)):
            raise ValueError("expected positive integer line and column")
        size = len(self._source.source)
        starts = self._source.starts
        if line > len(starts):
            raise ChalkError("locate", "line outside source", Span(size, size))
        point = starts[line - 1] + column - 1
        last = starts[line] - 1 if line < len(starts) else size
        if point > last:
            raise ChalkError("locate", "column outside source line", Span(last, last))
        return point

    def locate(self, line: int, column: int) -> Location:
        """Match a one-based character position, including newline and EOF."""
        offset = self._offset(line, column)
        hits, calls = [], []

        def visit(low: int, high: int) -> None:
            if low == high or self._entries[low][0] > offset:
                return
            mid = (low + high) // 2
            if self._maximum[mid] <= offset:
                return
            start, end, pc, call = self._entries[mid]
            visit(low, mid)
            if start <= offset < end:
                (calls if call else hits).append(pc)
            if start <= offset:
                visit(mid + 1, high)

        visit(0, len(self._entries))
        instructions, markers = [], []
        relevant = set()

        def include(site: int | None) -> None:
            while site is not None and site not in relevant:
                relevant.add(site)
                site = self._frames[site].parent

        for pc in sorted(hits):
            ins = self._code[pc]
            row = Address(pc, ins.op, ins.arg, ins.span, *self._source.location(ins.span.start),
                          self._heights[pc], self._owners[pc])
            (markers if ins.op in STOP_OPS else instructions).append(row)
            include(row.frame)
        for site in calls:
            include(site)
        return Location(line, column, offset, tuple(instructions), tuple(markers),
                        tuple(sorted(calls)), tuple(self._frames[i] for i in sorted(relevant)))


def locate(program: Program, line: int, column: int) -> Location:
    """Convenience query. Reuse AddressMap for multiple cursors in one program."""
    return AddressMap(program).locate(line, column)
