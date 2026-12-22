"""Interleave several instances without callbacks, threads or nondeterminism."""
from collections import deque
from pathlib import Path

from chalkstep import Machine, compile_source, restore_session, save_session


def main():
    source = Path(__file__).with_name("gcd_inputs.chalk").read_text(encoding="utf-8")
    compiled = compile_source(source)
    tasks = deque()
    for a, b in [(1071, 462), (270, 192), (0, 13)]:
        tasks.append((f"gcd({a},{b})", Machine(compiled, inputs={"a": a, "b": b}, limit=200)))
    round_trip_done = False
    while tasks:
        label, vm = tasks.popleft()
        reason = vm.run_for(10)
        if reason == "halt":
            print(f"{label} = {vm.output[0]} after {vm.steps} instructions")
        else:
            if not round_trip_done:
                vm = restore_session(save_session(vm), max_limit=200)
                round_trip_done = True
            tasks.append((label, vm))


if __name__ == "__main__":
    main()
