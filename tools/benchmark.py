"""An offline, reproducible microbenchmark. No dependencies or network access."""
import platform
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from chalkstep import Machine, compile_source, dumps, interpret, loads, verify

ROUNDS = 11
REPEATS = 25


def measure(label, operation):
    operation()
    samples = []
    for _ in range(ROUNDS):
        start = perf_counter_ns()
        for _ in range(REPEATS):
            operation()
        samples.append((perf_counter_ns() - start) / REPEATS / 1000)
    print(f"{label:31} {median(samples):9.1f} µs  [{min(samples):.1f}, {max(samples):.1f}]")


def main():
    path = Path(__file__).resolve().parents[1] / "examples/primes.chalk"
    source = path.read_text(encoding="utf-8")
    program = compile_source(source)
    encoded = dumps(program)
    machine = Machine(program)
    result = machine.run()
    expected = (2, 3, 5, 7, 11, 13, 17, 19, 23, 29)
    if result.output != expected or interpret(source).output != expected:
        raise RuntimeError("benchmark results disagree")
    print(platform.python_implementation(), platform.python_version(),
          platform.system(), platform.machine())
    print(f"{path.name}: {len(program.code)} instructions, {result.steps} executed, "
          f"max stack {machine.verification.max_stack}, {len(encoded)} JSON bytes")
    print(f"Median per operation over {ROUNDS} batches of {REPEATS}, [min, max]")

    def execute():
        machine.restart()
        return machine.run()

    measure("compile + verify", lambda: compile_source(source))
    measure("verify only", lambda: verify(program))
    measure("decode + verify", lambda: loads(encoded))
    measure("restart + execute", execute)
    measure("parse + resolve + interpret", lambda: interpret(source))


if __name__ == "__main__":
    main()
