# Predict the next instruction

Try a question before committing a step. The [GCD program](../examples/gcd.chalk) starts with 1,071 and 462.

```sh
python3 -m chalkstep debug examples/gcd.chalk --break-pc 14
```

Type `continue` and `predict`. The debugger asks about MOD at PC 14.

```text
#15  pc=14  MOD  @5:23  stack=[1071, 462]  New top of stack? (or fault / limit)
```

The first two multiples of 462 are 462 and 924. The third would exceed 1,071. Subtract 924 and enter `predict 147`. Then type `preview`.

```text
#15  pc=14  MOD  @5:23  stack=[1071, 462] -> [147]  next pc=15
```

Type `state` to check that the stack still holds both operands. Type `step` to commit MOD. At the following STORE, try `predict 147` again. The destination is the local variable `remainder`. A second `preview` shows its slot changing from unset to 147. Remove the address stop with `delete-pc 14` and type `continue`.

The [scripted version](../examples/predict.txt) also asks about the first conditional jump. It tries an incorrect answer before the correct one. The run still takes 74 committed instructions and prints 21.

```sh
python3 -m chalkstep debug examples/gcd.chalk < examples/predict.txt
```

For a sequence of questions with feedback and a score, try the [practice command](practice.md).

## What counts as an answer?

| Instruction | Answer |
| --- | --- |
| PUSH, LOAD, arithmetic, comparisons and boolean operations | New top of the stack |
| INPUT, STORE | New value in the destination slot |
| CLEAR | `unset` |
| PRINT | Integer that would be emitted |
| MARK, SITE, JUMP, JZ | Zero-based next instruction address |
| ASSERT | `ok` if true, `fault` if false |
| HALT | `halt` |

Use `fault` for any runtime error, including division by zero, and `limit` for an exhausted execution or [output allowance](output.md). Integer answers must fit a signed 64-bit value. Expressions and commands cannot be used as answers. A wrong guess leaves the same question available. Previewing a fault leaves the actual execution paused and the session's exit status unchanged.

## Python host

```python
from chalkstep import Machine, assemble, question

vm = Machine(assemble("PUSH 6\nPUSH 7\nMUL\nPRINT\nHALT"), history=1)
assert vm.run_for(2) == "yield"
item = question(vm)
assert item.check("42") and not item.check("41")
next_event = vm.preview()
assert next_event.after == (42,)
assert vm.stack == (6, 7) and vm.spent == 2
assert vm.step() == next_event
assert vm.run().output == (42,)
assert vm.preview() is None
```

`Machine.preview()` forecasts exactly one `step()`, including the next PC, complete stacks, source position and any write or print. It ignores stop requests in the same way as stepping. An impending execution error raises `ChalkError` without committing. A halted machine returns `None`.

The shadow uses the same interpreter and copies only the bounded operand stack and slot array. It starts with no history, an empty private output buffer and the remaining output allowance. It leaves the live output, step counters, history, breakpoints, watch notifications and condition diagnostics untouched.

`question(vm)` produces an immutable `Question` at a live boundary. Show `.prompt`, call `.check(reply)` on a short answer string and reveal `.explanation` when desired. The record includes `.answer` for local teaching tools. Asking a question after HALT raises `ValueError`.
