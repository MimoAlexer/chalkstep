"""Create bounded lesson fixtures from observed behavior, without running snippets."""
from __future__ import annotations

import json
from typing import BinaryIO, Iterable, Iterator

from .batch import MAX_ROW, TOTAL_LIMIT, Batch, decode_inputs
from .lessons import MAX_EXPECTED, MAX_SUITE, MAX_TESTS, load_cases
from .model import DEFAULT_LIMIT, ChalkError, Program, Result, Span


def _error(text: str) -> ChalkError:
    return ChalkError("record", text, Span(0, 0))


class _Suite:
    """Check encoded size incrementally so a late failure cannot emit a prefix."""

    def __init__(self, include_globals: bool):
        if type(include_globals) is not bool:
            raise TypeError("include_globals must be a boolean")
        self.exact = include_globals
        version = 2 if include_globals else 1
        self.prefix = '{"format":"chalkstep-tests/' + str(version) + '","cases":[\n'
        self.suffix = "\n]}\n"
        self.rows: list[str] = []
        self.size = len(self.prefix) + len(self.suffix)

    def add(self, name: str, inputs: dict[str, int], observed: Result | dict) -> None:
        row = {"name": name, "inputs": inputs}
        if isinstance(observed, Result):
            if len(observed.output) > MAX_EXPECTED:
                raise _error(f"{name} exceeds {MAX_EXPECTED} expected output values")
            row["output"] = observed.output
            if self.exact:
                row["globals"] = observed.globals
        else:
            row["error"] = {"phase": observed["phase"], "message": observed["message"]}
        encoded = "  " + json.dumps(row, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
        self.size += len(encoded) + (2 if self.rows else 0)
        if self.size > MAX_SUITE:
            raise _error("recorded suite would exceed 1 MiB")
        self.rows.append(encoded)

    def finish(self) -> str:
        if not self.rows:
            raise _error("expected at least one input row")
        text = self.prefix + ",\n".join(self.rows) + self.suffix
        load_cases(text)
        return text


def witness_suite(inputs: dict[str, int], observed: Result | dict, exact: bool) -> str:
    """Reuse the already observed left side of a completed comparison pair."""
    suite = _Suite(exact)
    suite.add("counterexample", inputs, observed)
    return suite.finish()


def input_rows(stream: BinaryIO) -> Iterator[dict[str, int]]:
    for number in range(1, MAX_TESTS + 2):
        raw = stream.readline(MAX_ROW + 1)
        if not raw:
            return
        if number > MAX_TESTS:
            raise _error(f"recording exceeds {MAX_TESTS} cases")
        if len(raw) > MAX_ROW:
            raise _error(f"row {number} exceeds 64 KiB")
        try:
            yield decode_inputs(raw)
        except ChalkError as exc:
            raise _error(f"row {number}  {exc.message}") from None


def record_suite(program: Program, rows: Iterable[dict[str, int]], *, include_globals: bool = False,
                 limit: int = DEFAULT_LIMIT, total_limit: int = TOTAL_LIMIT,
                 output_limit: int | None = None) -> str:
    """Record complete successes and runtime faults as a portable lesson document."""
    builder = _Suite(include_globals)
    batch = Batch(program, limit=limit, total_limit=total_limit, output_limit=output_limit)
    for i, inputs in enumerate(rows, 1):
        if i > MAX_TESTS:
            raise _error(f"recording exceeds {MAX_TESTS} cases")
        try:
            outcome = batch.execute(inputs)
        except ChalkError as error:
            if error.phase != "runtime":
                raise _error(f"row {i}  {error.message}") from None
            outcome = {"phase": error.phase, "message": error.message}
        builder.add(f"case {i}", inputs, outcome)
    return builder.finish()
