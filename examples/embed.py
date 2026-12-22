"""A small host loop. The language never receives a Python object or callback."""
from pathlib import Path

from chalkstep import Machine, compile_source, dumps, loads


def main():
    source = Path(__file__).with_name("gcd.chalk").read_text(encoding="utf-8")
    program = compile_source(source, "gcd.chalk")
    archive = dumps(program)
    machine = Machine(loads(archive), limit=1000)
    machine.add_breakpoint(5)
    while machine.resume() == "breakpoint":
        names = machine.variables
        print(f"a={names['a']}, b={names['b']}")
    print(f"gcd={machine.output[0]} in {machine.steps} instructions")
    assert machine.output == (21,)


if __name__ == "__main__":
    main()
