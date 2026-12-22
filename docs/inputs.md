# Pass integers to a compiled program

An input declaration binds a value supplied by the host. Every input is a plain signed 64-bit integer, copied before execution begins. There is no callback from the guest to the host. The program can change its own variables without changing the original data.

```text
input price;
input count;
assert price >= 0 && count >= 0;
print price * count;
```

Declarations must come first at the top level. Each name must be unique and every declared input must be present. An unexpected key, missing name, boolean, string, null, float or out-of-range integer is an error. A declaration has a MARK instruction, so a breakpoint on that declaration shows the state before the slot is assigned.

## Python host

```python
from chalkstep import Batch, Machine, compile_source, interpret

source = "input price; input count; print price * count;"
program = compile_source(source)
assert program.inputs == ("price", "count")

cart = {"price": 19, "count": 3}
vm = Machine(program, inputs=cart)
assert vm.run().output == (57,)
vm.restart(inputs={"price": 7, "count": 4})
assert vm.run().output == (28,)
assert interpret(source, inputs=cart).output == (57,)

batch = Batch(program, limit=100, total_limit=500)
for row in (cart, {"price": 7, "count": 4}):
    print(batch.execute(row).output)
```

Use a plain Python dict with exact string keys and exact int values. Subclasses are rejected. `restart()` keeps the last validated input snapshot and original breakpoints. `restart(inputs=...)` validates a replacement before touching the previous state. `restart(limit=...)` changes the budget for subsequent runs.

## Command line

Use repeatable `--input NAME=INTEGER` with source, saved code, the reference interpreter or the debugger. CLI values support a sign and one to nineteen decimal digits. Duplicated flags are usage errors. A missing or extra declared binding is an input error.

Run `python3 -m chalkstep check examples/gcd_inputs.chalk` to see all
required names in declaration order. Plain-text `verify` gives the same
information for a bytecode file. If you forget values, the CLI points to
the first missing declaration and shows flags for all missing names. The
zeros are examples. Choose values that satisfy your program's assertions.

Python hosts can catch `InputMismatch`, a subclass of `ChalkError`,
and inspect its `missing` and `unexpected` tuples. Missing names follow
declaration order. Unexpected names follow the supplied dictionary.
The original error message and position stay the same for recorded
expectations. Type and range errors are still ordinary input errors.

```sh
python3 -m chalkstep run examples/gcd_inputs.chalk --input a=270 --input b=192 --reference
python3 -m chalkstep compile examples/gcd_inputs.chalk -o pairs.chb
python3 -m chalkstep batch pairs.chb examples/pairs.jsonl --bytecode
```

The first two rows of the batch output look like this.

```json
{"case":1,"steps":70,"output":[21],"globals":{"a":21,"b":0}}
{"case":2,"steps":86,"output":[6],"globals":{"a":6,"b":0}}
```

Each physical line in CASES must be one UTF-8 JSON object. Empty lines, duplicate keys and malformed records produce per-row errors. Successful rows report output, globals and committed instruction count. A failing row has `case`, `steps` and an `error` containing `phase`, `message`, `start` and `end`. Error offsets refer to the program. A row without a source site uses 0, 0.

Use `-` for the program or the input stream, never both at once. Normal per-row failures are reported on stdout and give exit status 1 at the end of the batch. Use stderr for command or file errors.

A batch accepts up to 1,024 rows and 65,536 bytes per row including its line ending. Each case gets at most `--limit` instructions (100,000 by default). The shared `--total-limit` defaults to 1,000,000. Execution faults consume steps already committed. Invalid bindings consume zero. An oversized row, an excess row, or a row submitted after exhaustion produces a terminal error record and stops the stream.
