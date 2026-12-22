# See the caller and pause on a result

The [distance formula](functions.md) adds the results of two calls to square. The definition is on line 2. Which call ran, and what did it return?

```sh
python3 -m chalkstep debug examples/functions.chalk --input x=3 --input y=4
```

Enter `break 2`, `continue` and `frames`. The outer call is first.

```text
  1  distance2  called at 6:9  defined at 3:1  return pc=37
  2  square  called at 3:32  defined at 2:1  return pc=23
```

Now enter the following commands in order. The PCs refer to the default compiler.

| Command | Current PC | Stack | Remaining work |
| --- | ---: | --- | --- |
| `finish` | 23 | [9] | Calculate the second difference |
| `next` | 27 | [9] | Square the difference 4 |
| `frames` | 27 | [9] | The second square was called at 3:50 |
| `finish` | 32 | [9, 16] | Add the two results |
| `finish` | 37 | [25] | Store the sum in d |
| `back` | 36 | [25] | Clear the last parameter of distance2 again |
| `over` | 37 | [25] | The function has returned |
| `continue` | 41 | [] | The program has printed 25 and halted |

Run [the whole script](../examples/frames.txt), including three value explanations, with the following command.

```sh
python3 -m chalkstep debug examples/functions.chalk --input x=3 --input y=4 < examples/frames.txt
```

If a multiplication overflows, the [fault report](faults.md) identifies the exact call without any breakpoints.

## Choose how to step

- `next` stops at the next statement or inlined function entry.
- `over` or `o` outside an active call runs to the next statement or halt, passing over any function entries. Inside a call it finishes the innermost active function.
- `finish` runs through the active function's cleanup and pauses with its result on the stack. It reports a helpful error if no function is active.
- `frames` displays all calls active at the current PC, including when an operator has faulted. It does not change the machine.
- Explicit stepping ignores breakpoints and watchpoints. Faults and budget limits still stop it. Use `continue` when you want the intervening stops.

A function becomes active when execution reaches its SITE after its parameters are bound. Other calls during argument evaluation belong to the surrounding expression. A return position is the first instruction after the body and cleanup. Nested calls with no parameters may share a return position, as in `fn a()=1; fn b()=a(); print b();`. Finishing a can finish b at the same PC.

## Embed the debugger

```python
from chalkstep import Machine, compile_source, dumps, loads

src = "fn plus(x)=x+1;\nprint 4 * plus(2);"
vm = Machine(loads(dumps(compile_source(src))), history=32)
vm.add_breakpoint(1)
assert vm.resume() == "breakpoint"
frame, = vm.frames
assert src[frame.call.start:frame.call.end] == "plus"
assert vm.stack == (4,)
assert vm.finish() == "return"
assert vm.pc == frame.end and vm.stack == (4, 3)
vm.back()
assert vm.frames == (frame,)
assert vm.step_over() == "return"
assert vm.run().output == (12,)
```

The compiler records one immutable Frame per emitted function entry. Each records the SITE PC, exclusive end PC and source span of the name at the call. The definition header comes from the SITE instruction. The VM indexes these ranges by entry PC and nesting parent. A frame lookup starts with a binary search, then follows at most 96 parent links. Rewinding and restoring a session automatically recover the active frames from the PC. Neither operation needs a second undo log.

## What the verifier establishes

The [bytecode format](bytecode.md) carries the ranges in entry order. A table covers every SITE once. Intervals can nest or be disjoint. Calls may share their last instruction. A branch can skip a whole call, but cannot enter its middle or leave through an unrelated instruction. Inside an expression, control moves forward, statement operations are excluded, every operation leaves the caller's waiting operands intact and the return height adds exactly one result.

The verifier checks these properties even for bytecode supplied by an embedder. It cannot authenticate source names or assert that the source text generated those instructions. A hand-written assembly listing or older bytecode can contain a bare SITE with no range metadata. It still supports ordinary stepping and breakpoints. Call listings and `finish` need the compiler's ranges. Keep the compiled bytecode when you want to preserve them.
