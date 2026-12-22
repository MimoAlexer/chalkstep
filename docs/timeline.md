# Find the step that changed a result

The [Euclid timeline script](../examples/timeline.txt) runs the entire GCD example before setting its first breakpoint. A learner can decide which value to inspect after seeing the result.

```sh
python3 -m chalkstep debug examples/gcd.chalk < examples/timeline.txt
```

Run the same command without redirection to explore one step at a time.

## Inspect the end

Type `continue` and `history 4`. The program prints 21. Its last four committed steps are still available.

```text
#71  pc=29  10:1  MARK
#72  pc=30  10:7  LOAD 0  [] -> [21]
#73  pc=31  10:1  PRINT  [21] -> []  printed 21
#74  pc=32  11:1  HALT
```

The small lists show the operands consumed and values produced by that instruction. Other values may remain below them on the stack. The number after `#` identifies this occurrence on the current timeline. A PC can occur many times in a loop.

## Search backward

Type `when 5 b > 100`, `reverse` and `value b`. The debugger finds the most recent visit to line 5 with a divisor above 100. The historical value of b is 147. The later visit with b equal to 21 does not qualify.

Add `watch remainder`. The first `reverse` lands just after the previous iteration cleared the local variable. The next `reverse` lands just after its assignment. Type `history 2`.

```text
#15  pc=14  5:23  MOD  [1071, 462] -> [147]
#16  pc=15  5:9  STORE 2  [147] -> []  slot 2 None -> 147
```

Type `rewind 15`. This moves to the instant **before** step 15. The operands are on the stack again. Type `step` and `why stack 0` to see how the remainder was produced.

Use `unwatch remainder`, `delete 5` and `continue` to finish. You will see 21 again. The final logical length is 74 steps. The debugger charged 134 instructions because it repeated the last 60.

## Stop rules

* `history` lists ten recent instructions by default. Choose 1 through 1,024 with `history N`. A failed instruction has no committed history entry.
* `rewind N` requires step N to be retained. The next execution will perform step N again. Branch numbers from [decisions](decisions.md) and producer numbers from [why](why.md) work directly.
* `reverse` uses the line and instruction breakpoints, watches and conditions active **now**. Each condition is checked against the values visible at that earlier instant. A failing condition stops at its source marker for inspection.
* A reverse search always moves to a strictly earlier instant. If a write and the next statement share a stop, the statement breakpoint takes priority. With no matching earlier event in retained history the search reports a diagnostic and preserves the entire machine state.
* A successful rewind discards later events and removes any later values from the machine's output. The terminal keeps what it already printed. No rewind refunds the instruction allowance. Use `restart` for a fresh run, or [save a session](sessions.md) first to keep another copy of your current position.

## Python

```python
from pathlib import Path
from chalkstep import Machine, compile_source

source = Path("examples/gcd.chalk").read_text(encoding="utf-8")
vm = Machine(compile_source(source), history=128)
vm.run()
vm.add_breakpoint(5, condition="b > 100")
assert vm.reverse_continue() == "breakpoint"
assert vm.variables["b"] == 147
vm.rewind(15)
assert vm.stack == (1071, 462)
step = vm.step()
assert step == vm.recent(1)[0]
assert step.after == (147,)
```

`recent()` reconstructs ordinary Trace objects in execution order from the compact [undo log](rewind.md). It needs no reexecution. The Python default history capacity is zero. The CLI retains 4,096 entries by default.
