# Embed the small engine

Build the engine when your host needs the compiler, verifier and execution machinery without the full command line, exercises or authoring tools. Run these commands from an extracted source release with Python 3.11 or newer.

```sh
python3 -m tools.core chalkstep-core.zip
python3 -I -S examples/core_host.py chalkstep-core.zip
```

The first command stages a candidate in a temporary directory. It runs the [host example](../examples/core_host.py) there in isolated mode with site packages disabled. Only after that check succeeds does it create the requested new file. Existing files are protected. The second command runs the host directly against that file.

For the inputs 3 and 4, the example pauses at the first multiplication at PC 21. The VM, reference interpreter and restored debugger session all produce 25. It also asks the JSON Lines controller for the output of a fresh execution.

## Use it in a Python application

Copy the generated archive next to a trusted host script. You can also extract the `chalkstep_core` directory into your package search path.

```python
from pathlib import Path
import sys

engine = Path(__file__).with_name("chalkstep-core.zip")
sys.path.insert(0, str(engine))
import chalkstep_core as chalk

source = "input count; print 6 * count;"
program = chalk.compile_source(source, "scores.chalk")
vm = chalk.Machine(program, inputs={"count": 7}, limit=40, output_limit=1)
assert vm.run().output == (42,)
assert chalk.interpret(source, inputs={"count": 7}).output == (42,)
```

Only use a trusted, locally built Python archive. Its contents are host software. A learner supplies Chalkstep **source or verified bytecode** as data to that software. Never place a learner-supplied ZIP or a path from a program on Python's import search path.

## Choose a distribution

| Distribution | Use it for |
| --- | --- |
| `chalkstep_core` ZIP | A Python host embedding the language and VM with no installation |
| [Full wheel](install.md) | A Python environment using the complete `chalkstep` package and CLI |
| [Portable application](portable.md) | A standalone command line that includes the workbook |
| [CSB file](binary.md) | One saved guest program for any of these hosts |

The small ZIP contains 18 original modules and one generated package initializer. The builder follows relative imports, including imports inside functions, to collect the source files. Every engine module is copied byte for byte from the full package. The core includes an optional [worklist trace](worklist.md). Exact sizes depend on compression. The builder reports the byte count and SHA-256 digest of each copy.

## Keep the packages independent

The `chalkstep_core` namespace can coexist with `chalkstep`. Each package has its own Python class identities. Exchange data across packages using the verified wire formats. An in-memory `Program` belongs to the package that created it.

```python
import chalkstep
import chalkstep_core

compiled = chalkstep.compile_source("print -7 % 3;")
blob = chalkstep.pack(compiled)
loaded = chalkstep_core.decode_program(blob)
assert chalkstep_core.Machine(loaded).run().output == (-1,)
```

The core exports `compile_source`, `verify`, `Machine`, `run`, `interpret`, `assemble`, `disassemble`, the JSON and binary formats, [session replay](sessions.md), [trace checking](traces.md) and the [stream controller](control.md). Inspect `chalkstep_core.__all__` for the full list. It has no command-line entry point.

Run `python3 -m unittest tests.test_core` to check reproducible builds and exercise the same compiled programs under both packages. The isolated child process verifies all 130 workbook inputs against its own reference interpreter and returns exact bytes through the JSON program format. The parent checks normal outputs, globals, step counts and the 24 expected runtime diagnostics.
