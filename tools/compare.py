"""Measure a single optional compiler pass without including compile time."""
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from chalkstep import Machine, compare_optimization


def main():
    file = Path(__file__).resolve().parents[1] / "examples/discount.chalk"
    diff = compare_optimization(file.read_text(encoding="utf-8"))
    print(diff.render())
    machines = [Machine(p, inputs={"items": 1000}) for p in (diff.original, diff.optimized)]
    timings = [[], []]
    for index in range(12):
        # Alternate order to avoid giving the same variant a systematic warm-up advantage.
        for variant in ((0, 1) if index % 2 == 0 else (1, 0)):
            vm = machines[variant]
            vm.restart()
            start = perf_counter_ns()
            result = vm.run()
            elapsed = (perf_counter_ns() - start) / 1_000_000
            if result.output != (7_507_500,):
                raise RuntimeError("unexpected result")
            if index:
                timings[variant].append(elapsed)
    for label, machine, times in zip(("original", "optimized"), machines, timings):
        print(f"{label:10} {machine.steps} instructions, median {median(times):.3f} ms "
              f"[{min(times):.3f}, {max(times):.3f}] across {len(times)} runs")


if __name__ == "__main__":
    main()
