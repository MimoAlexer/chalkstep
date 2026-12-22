"""Run independent input rows with a shared instruction budget."""
from __future__ import annotations

import json
from typing import BinaryIO, Iterator

from .model import DEFAULT_LIMIT, ChalkError, Program, Result, Span, require_limit
from .verify import verify
from .profile import Profile
from .vm import Machine

TOTAL_LIMIT = 1_000_000
MAX_CASES = 1024
MAX_ROW = 65_536


def _invalid(message: str) -> ChalkError:
    return ChalkError("input", message, Span(0, 0))


def _object(pairs: list[tuple]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise _invalid("duplicate input key")
    return obj


def _integer(token: str) -> int:
    if len(token) > 20:
        raise _invalid("input integer is too large")
    return int(token)


def _invalid_number(token: str):
    raise _invalid("input numbers must be integers")


def decode_inputs(line: bytes) -> dict[str, int]:
    """Accept one UTF-8 JSON object. The VM validates its exact names and values."""
    try:
        data = json.loads(line.decode("utf-8"), object_pairs_hook=_object,
                          parse_int=_integer, parse_float=_invalid_number,
                          parse_constant=_invalid_number)
    except (ValueError, RecursionError):
        raise _invalid("expected a UTF-8 JSON object") from None
    if type(data) is not dict:
        raise _invalid("each input row must be a JSON object")
    return data


class Batch:
    """Reuse one verified program. Every call starts with fresh VM state."""

    def __init__(self, program: Program, *, limit: int = DEFAULT_LIMIT,
                 total_limit: int = TOTAL_LIMIT, profile: Profile | None = None,
                 output_limit: int | None = None, history: int = 0):
        require_limit(limit)
        require_limit(total_limit)
        verify(program)
        if profile is not None and profile.program is not program:
            raise ValueError("profile requires the same compiled program")
        self._profile = profile
        self._limit = limit
        self._remaining = total_limit
        self._attempts = 0
        # Allocate once. These placeholder values are never executed.
        self._machine = Machine(program, inputs={name: 0 for name in program.inputs},
                                limit=limit, output_limit=output_limit, history=history)

    @property
    def remaining(self) -> int:
        return self._remaining

    @property
    def attempts(self) -> int:
        return self._attempts

    def execute(self, inputs: dict[str, int]) -> Result:
        if self._remaining == 0:
            raise ChalkError("limit", "batch instruction budget exhausted", Span(0, 0))
        if self._attempts == MAX_CASES:
            raise ChalkError("limit", f"batch exceeds {MAX_CASES} cases", Span(0, 0))
        self._attempts += 1
        if type(inputs) is not dict:
            raise _invalid("expected an input object")
        self._machine.restart(inputs=inputs, limit=min(self._limit, self._remaining))
        try:
            if self._profile is not None:
                return self._profile.measure(self._machine)
            return self._machine.run()
        finally:
            # Partial runs consume their committed instructions too.
            self._remaining -= self._machine.steps


def records(batch: Batch, stream: BinaryIO) -> Iterator[dict]:
    """Yield a structured result or error for each bounded input row."""
    number = 0
    while line := stream.readline(MAX_ROW + 1):
        number += 1
        previous = batch.remaining
        terminal = number > MAX_CASES or len(line) > MAX_ROW or previous == 0
        try:
            if number > MAX_CASES:
                raise ChalkError("limit", f"batch exceeds {MAX_CASES} rows", Span(0, 0))
            if len(line) > MAX_ROW:
                raise ChalkError("limit", f"row exceeds {MAX_ROW} bytes", Span(0, 0))
            if previous == 0:
                raise ChalkError("limit", "batch instruction budget exhausted", Span(0, 0))
            result = batch.execute(decode_inputs(line))
        except ChalkError as exc:
            yield {"case": number, "steps": previous - batch.remaining,
                   "error": {"phase": exc.phase, "message": exc.message,
                             "start": exc.span.start, "end": exc.span.end}}
            if terminal:
                return
        else:
            yield {"case": number, "steps": result.steps, "output": result.output,
                   "globals": result.globals}
