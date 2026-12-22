# Go straight to a recorded step

The [GCD program](../examples/gcd.chalk) uses one remainder instruction three times. A breakpoint on PC 14 finds all three visits. A step number chooses one.

| Step | Incoming stack | MOD leaves |
| ---: | --- | ---: |
| 15 | [1071, 462] | 147 |
| 33 | [462, 147] | 21 |
| 51 | [147, 21] | 0 |

```sh
python3 -m chalkstep debug examples/gcd.chalk --start-step 33 < examples/seek.txt
```

The [commands](../examples/seek.txt) preview the second visit, move forward with `seek 51`, then rewind with `seek 15`. Before step 15 the machine has committed 14 instructions on its current timeline and spent 50 in total. The final `continue` prints 21. The debugger reports 74 logical steps and 110 charged instructions. Previewing a result costs no execution steps.

Use the same **program, inputs and optimization setting** that generated the step numbers in a [trace comparison](trace-diff.md), [walkthrough](walk.md) or [history](timeline.md). Changing the bytecode can change these numbers.

## What a seek does

* `seek N` stops **before** the one-based step N. `seek 1` targets entry. On a fresh run, `--start-step N` does the same thing before the first prompt. You can use the option with `debug` or `resume`.
* Forward movement executes and charges the intervening instructions. It skips intermediate breakpoints, conditional probes and watches. A following `continue` passes over a breakpoint at the arrival point once. It can stop at the same PC on a later loop iteration.
* If the program halts first, the debugger shows HALT and its true step count. If it faults first, inspect the committed prefix and the unchanged incoming stack. A fault remains active until you move to an earlier step or restart the debugger.
* A backward seek uses the same retained history as `rewind N`. An unavailable target leaves the machine unchanged. To revisit an evicted step, start a fresh run with `--start-step` and an appropriate `--history` capacity.
* Terminal output includes new PRINTs on the way forward. Undo removes later prints from logical output, while the terminal keeps what it displayed. Use `output` to see the current list.

## Embed it

```python
from pathlib import Path
from chalkstep import Machine, compile_source

source = Path("examples/gcd.chalk").read_text(encoding="utf-8")
vm = Machine(compile_source(source), history=64)
assert vm.seek(33) == "seek"
assert vm.stack == (462, 147)
assert vm.preview().after == (21,)
vm.seek(51)
vm.seek(15)
assert (vm.steps, vm.spent) == (14, 50)
assert vm.run().output == (21,)
```

The [JSON Lines debugger](control.md) accepts `{"op":"seek","step":33}`. The response includes the current PC and counters. Ask for `state` to see the stack or `preview` to predict the effect.
