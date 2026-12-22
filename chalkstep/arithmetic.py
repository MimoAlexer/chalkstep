"""Checked integer operations shared by the VM and optional expression pass."""
from .model import ChalkError, Span, checked

BINARY_OPS = {"+": "ADD", "-": "SUB", "*": "MUL", "/": "DIV", "%": "MOD",
           "==": "EQ", "!=": "NE", "<": "LT", "<=": "LE", ">": "GT", ">=": "GE"}


def binary(op: str, a: int, b: int, span: Span) -> int:
    if op == "ADD":
        return checked(a + b, span)
    if op == "SUB":
        return checked(a - b, span)
    if op == "MUL":
        return checked(a * b, span)
    if op in ("DIV", "MOD"):
        if b == 0:
            raise ChalkError("runtime", "division by zero", span)
        magnitude = abs(a) // abs(b)
        q = -magnitude if (a < 0) != (b < 0) else magnitude
        return checked(q if op == "DIV" else a - q * b, span)
    if op == "EQ":
        return int(a == b)
    if op == "NE":
        return int(a != b)
    if op == "LT":
        return int(a < b)
    if op == "LE":
        return int(a <= b)
    if op == "GT":
        return int(a > b)
    if op == "GE":
        return int(a >= b)
    raise AssertionError(f"unhandled verified opcode {op}")
