"""Shared finite input grids for comparing programs and choosing tests."""
from __future__ import annotations

from itertools import product

from .model import MAX_INT, MAX_SLOTS, MIN_INT

MAX_COMBINATIONS = 4096


def input_grid(inputs: tuple[str, ...],
               domains: dict[str, tuple[int, int]]) -> tuple[dict, list, list]:
    """Validate the product size, then order coordinates by total input magnitude."""
    if (type(domains) is not dict or len(domains) > MAX_SLOTS
            or any(type(key) is not str for key in domains)):
        raise ValueError("expected a dictionary of named ranges")
    if set(domains) != set(inputs):
        raise ValueError("provide one range for each declared input and no other names")

    # Validate cardinality with integer arithmetic *before* constructing any
    # iterable over the range. A full signed 64-bit interval has 2**64 cases.
    base, variable, intervals = {}, [], []
    total = 1
    for key in sorted(domains):
        bounds = domains[key]
        if (type(bounds) is not tuple or len(bounds) != 2
                or any(type(v) is not int or not MIN_INT <= v <= MAX_INT for v in bounds)):
            raise ValueError(f"range for '{key}' needs two signed 64-bit integers")
        lo, hi = bounds
        if lo > hi:
            raise ValueError(f"lower endpoint exceeds upper endpoint for '{key}'")
        total *= hi - lo + 1
        if total > MAX_COMBINATIONS:
            raise ValueError(f"more than {MAX_COMBINATIONS} input combinations")
        base[key] = lo
        if lo < hi:
            variable.append(key)
            intervals.append(range(lo, hi + 1))

    # At most twelve varying coordinates fit under the product cap. Fixed
    # inputs contribute the same amount to every rank and stay outside it.
    def rank(values):
        return sum(abs(v) for v in values), tuple((abs(v), v < 0) for v in values)

    return base, variable, sorted(product(*intervals), key=rank)
