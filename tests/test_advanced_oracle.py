"""Independent oracles for the advanced workbook lessons."""

import calendar
from itertools import product
import json
from math import lcm
import unittest

from chalkstep import ChalkError, Machine, compile_source, lesson


LOW, HIGH = -(2**63), 2**63 - 1


def leap(year):
    if year > 0:
        return [int(calendar.isleap(year))]


def median(a, b, c):
    return [sorted((a, b, c))[1]]


def multiples(limit):
    if 0 <= limit <= 1000:
        def series(k):
            n = limit // k
            return k * n * (n + 1) // 2
        return [series(3) + series(5) - series(15)]


def _packings():
    # Dynamic programming over smaller orders, independent of the worked
    # solution's descending search and the fixtures' pair enumeration.
    best = [(0, 0)]
    for n in range(1, 501):
        choices = []
        for size, ds, dt in ((7, 1, 0), (10, 0, 1)):
            if n >= size and best[n - size] is not None:
                s, t = best[n - size]
                choices.append((s + ds, t + dt))
        best.append(min(choices, key=sum, default=None))
    return best


PACKINGS = _packings()


def packs(items):
    if 0 <= items <= 500:
        return [-1] if PACKINGS[items] is None else list(PACKINGS[items])


def table(rows, columns, cap):
    if 0 <= rows <= 12 and 0 <= columns <= 12 and 0 <= cap <= 144:
        sums = []
        for row in range(1, rows + 1):
            # Admissible values form an arithmetic progression of even multiples.
            step = lcm(row, 2)
            count = min(cap, row * columns) // step
            sums.append(step * count * (count + 1) // 2)
        return sums


ORACLES = {"leap": leap, "median": median, "multiples": multiples,
           "packs": packs, "table": table}


def expected(key, args):
    output = ORACLES[key](**args)
    if output is None:
        return {"error": {"phase": "runtime", "message": "assertion failed"}}
    return {"output": output}


def examples():
    years = (LOW, -1, 0, 1, 4, 100, 400, 1600, 1900, 1996, 2000, 2100, HIGH-3, HIGH)
    yield "leap", (dict(year=n) for n in years)
    triples = product((LOW, 0, HIGH), repeat=3)
    yield "median", (dict(a=a, b=b, c=c) for a, b, c in triples)
    limits = (-1, 0, 1, 2, 3, 5, 14, 15, 16, 29, 30, 31, 1000, 1001)
    yield "multiples", (dict(limit=n) for n in limits)
    sizes = range(-1, 502)
    yield "packs", (dict(items=n) for n in sizes)
    grids = (
        (0, 12, 144), (12, 0, 144), (5, 6, 0), (3, 7, 7), (3, 7, 8),
        (6, 10, 11), (6, 10, 12), (12, 12, 143), (12, 12, 144),
        (-1, 3, 20), (13, 3, 20), (3, -1, 20), (3, 13, 20),
        (3, 3, -1), (3, 3, 145),
    )
    yield "table", (dict(rows=r, columns=c, cap=m) for r, c, m in grids)


class AdvancedLessonOracle(unittest.TestCase):
    def test_published_cases_match_math(self):
        for key in ORACLES:
            cases = json.loads(lesson(key).suite)["cases"]
            self.assertTrue(cases, key)
            for case in cases:
                with self.subTest(lesson=key, case=case["name"]):
                    supplied = {k: case[k] for k in ("output", "error") if k in case}
                    self.assertEqual(expected(key, case["inputs"]), supplied)

    def test_solutions_on_independent_inputs(self):
        for key, cases in examples():
            program = compile_source(lesson(key).solution)
            for args in cases:
                with self.subTest(lesson=key, inputs=args):
                    want = expected(key, args)
                    try:
                        result = Machine(program, inputs=args).run()
                    except ChalkError as error:
                        got = {"error": {"phase": error.phase, "message": error.message}}
                    else:
                        got = {"output": list(result.output)}
                    self.assertEqual(want, got)
