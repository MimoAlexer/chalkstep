"""Generate programs without using either implementation to choose expressions."""
import random
import unittest

from chalkstep import ChalkError, Machine, compile_source, dumps, interpret, loads, run

SEED = 734121


def generate(seed=SEED, count=500):
    rng = random.Random(seed)
    operators = "+ - * / % == != < <= > >= && ||".split()

    def expr(depth):
        if depth <= 0 or rng.random() < 0.24:
            return rng.choice(["x", "y", "i", "-9", "-1", "0", "1", "7", "31", "65536"])
        if rng.random() < 0.18:
            return rng.choice(["!", "-"]) + "(" + expr(depth - 1) + ")"
        return f"({expr(depth - 1)} {rng.choice(operators)} {expr(depth - 1)})"

    for _ in range(count):
        yield f"""let x = {rng.randint(-12, 12)};
let y = {rng.randint(-8, 8)};
let i = 0;
while i < {rng.randint(1, 5)} {{
    if {expr(3)} {{
        let x = {expr(4)};
        y = {expr(3)};
        print x;
    }} else {{
        x = {expr(3)};
        print {expr(2)};
    }}
    i = i + 1;
}}
print {expr(4)};
"""


def observe(call):
    try:
        result = call()
    except ChalkError as exc:
        return "error", exc.phase, exc.span, exc.message
    return "ok", result.output, result.globals


class DifferentialTests(unittest.TestCase):
    def test_generated_programs_and_serialized_replay(self):
        successes = failures = 0
        for index, source in enumerate(generate()):
            with self.subTest(seed=SEED, index=index):
                expected = observe(lambda: interpret(source))
                if expected[0] == "ok":
                    successes += 1
                else:
                    self.assertEqual(expected[1], "runtime")
                    failures += 1
                self.assertEqual(observe(lambda: run(source)), expected, source)
                self.assertEqual(observe(lambda: run(source, optimize=True)), expected, source)
                compiled = loads(dumps(compile_source(source)))
                self.assertEqual(observe(lambda: Machine(compiled).run()), expected, source)
        self.assertGreater(successes, 100)
        self.assertGreater(failures, 100)
