# Which call overflowed?

The [distance program](../examples/functions.chalk) computes `square(bx - ax) + square(by - ay)`. Both calls execute the multiplication on line 2. Try making just the second coordinate too large to square.

```sh
python3 -m chalkstep run examples/functions.chalk --input x=3 --input y=3037000500
```

The program deliberately exits with status 1. The operator position and the two active calls tell you which value to investigate.

```text
examples/functions.chalk:2:18: runtime: signed 64-bit integer overflow
  fn square(x) = x * x;
                   ^
  distance2  called at 6:9  defined at 3:1
  square  called at 3:50  defined at 2:1
```

Move the large input to x and set y to 3. The failing operator is still at 2:18. The call to square now starts at 3:32. The reference interpreter and both VM modes agree. A caller only appears after its arguments have been evaluated. For `twice(inverse(0))` the failure inside inverse occurs before twice has begun.

## Inspect the operands

```sh
python3 -m chalkstep walk examples/functions.chalk --input x=3 --input y=3037000500 --start 27 --count 6
python3 -m chalkstep debug examples/functions.chalk --input x=3 --input y=3037000500 --start-step 31
```

In the default compiler, step 31 would multiply the top two stack entries. The 9 below them belongs to the first successful call. Type `frames`, `preview` and `why stack 1` to inspect this state. No failed multiplication is committed.

## Use the same call chain in a host

```python
from pathlib import Path
import chalkstep as c

source = Path("examples/functions.chalk").read_text(encoding="utf-8")
try:
    c.run(source, inputs={"x": 3, "y": 3037000500})
except c.ChalkError as problem:
    assert [item.name for item in problem.calls] == ["distance2", "square"]
    inner = problem.calls[-1].report(c.SourceMap(source))
    assert inner["call"]["column"] == 50
    assert inner["definition"]["line"] == 2
```

Each `Invocation` has a name, the call's identifier span and the definition's header span. Calls run from outermost to innermost. Text errors show at most twelve calls. The complete sequence is available through `ChalkError.calls`, a walk's JSON `fault.calls` and the [controller's](control.md) error object when a call is active. [Crosscheck](crosscheck.md) compares call locations as well as the fault itself. The strict [trace recording](traces.md) retains its existing schema.

A trusted Python host can copy a diagnostic with `copy.deepcopy` or
receive it from a local process pool running the same package. The
exception keeps its type, source map, active calls and any verification
paths or output cap. Guest data never uses Python object serialization.
Use the [controller](control.md) for data-only diagnostics across trust
boundaries. Never deserialize Python objects supplied by a learner.

Assembly with a bare SITE has no verified call metadata. It cannot identify a source caller. Saved [bytecode](bytecode.md) with a frame table preserves the original locations.
