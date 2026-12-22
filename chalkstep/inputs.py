"""Validate all named inputs before executing the first instruction."""
from __future__ import annotations

from .model import MAX_INT, MAX_SLOTS, MIN_INT, ChalkError, Span


class InputMismatch(ChalkError):
    """Report every missing and unexpected input name in its original order."""

    def __init__(self, message: str, span: Span, required: tuple[tuple[str, Span], ...],
                 supplied: dict[str, int]):
        super().__init__("input", message, span)
        names = {name for name, _ in required}
        self.missing = tuple(name for name, _ in required if name not in supplied)
        self.unexpected = tuple(key for key in supplied if key not in names)


def bind(required: tuple[tuple[str, Span], ...], inputs: dict[str, int] | None) -> dict[str, int]:
    """Copy plain integer data. Do not call arbitrary mapping or numeric protocols."""
    if inputs is None:
        inputs = {}
    if type(inputs) is not dict or len(inputs) > MAX_SLOTS:
        raise ChalkError("input", f"expected an object with at most {MAX_SLOTS} inputs",
                         Span(0, 0))
    if any(type(name) is not str for name in inputs):
        raise ChalkError("input", "input names must be strings", Span(0, 0))
    snapshot = {}
    for name, span in required:
        if name not in inputs:
            raise InputMismatch(f"missing input '{name}'", span, required, inputs)
        value = inputs[name]
        if type(value) is not int or not MIN_INT <= value <= MAX_INT:
            raise ChalkError("input", f"input '{name}' must be a signed 64-bit integer", span)
        snapshot[name] = value
    for key in inputs:
        if key not in snapshot:
            raise InputMismatch(f"unexpected input {ascii(key[:64])}", Span(0, 0),
                                required, inputs)
    return snapshot
