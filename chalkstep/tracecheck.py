"""Check a bounded JSON Lines trace against a fresh, verified execution."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from io import BytesIO, StringIO
from typing import BinaryIO, TextIO

from .format import strict_json
from .model import DEFAULT_LIMIT, ChalkError, Program, SourceMap
from .vm import Machine, Trace

MAX_TRACE_LINE = 32 * 1024


def trace_record(event: Trace) -> dict:
    """Use JSON arrays for stack and slot records. Preserve every 64-bit value."""
    return {
        "step": event.step, "pc": event.pc, "op": event.op, "arg": event.arg,
        "start": event.start, "end": event.end, "line": event.line, "column": event.column,
        "before": list(event.before), "after": list(event.after), "next_pc": event.next_pc,
        "write": list(event.write) if event.write is not None else None, "printed": event.printed,
    }


def error_record(error: ChalkError, mapping: SourceMap, name: str, *, calls: bool = False) -> dict:
    """Keep the strict trace wire format stable. Other reports may include calls."""
    mapping = error.source_map or mapping
    line, column = mapping.location(min(error.span.start, len(mapping.source)))
    row = {"phase": error.phase, "message": error.message, "name": name,
           "line": line, "column": column, "start": error.span.start, "end": error.span.end}
    if calls and error.calls:
        row["calls"] = [item.report(mapping) for item in error.calls]
    return {"error": row}


@dataclass(frozen=True, slots=True)
class TraceIssue:
    record: int
    pc: int
    line: int
    column: int
    field: str
    message: str


@dataclass(frozen=True, slots=True)
class TraceCheck:
    ok: bool
    termination: str
    records: int
    steps: int
    prints: int
    max_stack: int
    issue: TraceIssue | None

    def report(self) -> dict:
        return asdict(self)

    def render(self) -> str:
        if self.issue:
            e = self.issue
            return (f"trace record {e.record}  pc={e.pc}  {e.line}:{e.column}  "
                    f"{e.field}  {e.message}")
        return (f"matched  {self.termination}  records={self.records}  steps={self.steps}  "
                f"prints={self.prints}  peak stack={self.max_stack}")


def _brief(value: object) -> str:
    # Never format arbitrarily nested input or emit control characters.
    if type(value) in (list, dict):
        return "array" if type(value) is list else "object"
    if type(value) is str:
        return ascii(value[:80]) + ("..." if len(value) > 80 else "")
    if value is None:
        return "null"
    if type(value) is bool:
        return "true" if value else "false"
    return str(value)


def _difference(expected, given, path: str = "") -> tuple[str, str] | None:
    # Only recurse along the known shallow shape of the expected record.
    if type(expected) is type(given):
        if type(expected) is dict:
            for key, value in expected.items():
                label = f"{path}.{key}" if path else key
                if key not in given:
                    return label, "missing field"
                problem = _difference(value, given[key], label)
                if problem:
                    return problem
            for key in given:
                if key not in expected:
                    return path or "record", f"unexpected field {_brief(key)}"
            return None
        if type(expected) is list:
            if len(expected) != len(given):
                return path, f"expected {len(expected)} entries, got {len(given)}"
            for i, (left, right) in enumerate(zip(expected, given)):
                problem = _difference(left, right, f"{path}[{i}]")
                if problem:
                    return problem
            return None
        if expected == given:
            return None
    return path or "record", f"expected {_brief(expected)}, got {_brief(given)}"


def _decode(row: bytes | str) -> object:
    if len(row) > MAX_TRACE_LINE:
        raise ValueError("trace line exceeds 32 KiB")
    if type(row) is bytes:
        row = row.decode("utf-8")
    elif type(row) is str:
        if len(row.encode("utf-8")) > MAX_TRACE_LINE:
            raise ValueError("trace line exceeds 32 KiB")
    else:
        raise TypeError("expected a text or binary stream")
    return strict_json(row, "trace")


def check_trace(program: Program, stream: str | bytes | TextIO | BinaryIO, *,
                inputs: dict[str, int] | None = None, limit: int = DEFAULT_LIMIT,
                allow_prefix: bool = False, output_limit: int | None = None) -> TraceCheck:
    """Compare records in order. Count only fully matched records and steps."""
    if type(allow_prefix) is not bool:
        raise TypeError("allow_prefix must be a boolean")
    if type(stream) is str:
        stream = StringIO(stream)
    elif type(stream) is bytes:
        stream = BytesIO(stream)
    elif not callable(getattr(stream, "readline", None)):
        raise TypeError("expected text, bytes or a readable stream")
    vm = Machine(program, limit=limit, inputs=inputs, output_limit=output_limit)
    records = steps = prints = peak = 0
    end = None

    def fail(field: str, message: str) -> TraceCheck:
        issue = TraceIssue(records + 1, pc, line, column, field, message)
        return TraceCheck(False, "mismatch", records, steps, prints, peak, issue)

    while True:
        pc = vm.pc
        line, column = vm.source_map.location(vm.instruction.span.start)
        try:
            row = stream.readline(MAX_TRACE_LINE + 1)
            if row in ("", b""):
                if end:
                    return TraceCheck(True, end, records, steps, prints, peak, None)
                if allow_prefix and records:
                    return TraceCheck(True, "prefix", records, steps, prints, peak, None)
                return fail("record", "trace ended before HALT or a fault")
            if end:
                return fail("record", f"unexpected data after {end}")
            given = _decode(row)
        except UnicodeError:
            return fail("record", "expected UTF-8")
        except (ValueError, ChalkError) as exc:
            return fail("record", str(exc))

        try:
            event = vm.step()
            expected = trace_record(event)
            if vm.halted:
                end = "halt"
        except ChalkError as error:
            event = None
            expected = error_record(error, vm.source_map, program.name)
            end = error.phase
        problem = _difference(expected, given)
        if problem:
            return fail(*problem)
        records += 1
        if event is not None:
            steps += 1
            prints += int(event.op == "PRINT")
            peak = max(peak, len(event.after))
