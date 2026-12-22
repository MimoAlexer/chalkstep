# Why did execution take this branch?

The award program can print the wrong value without an arithmetic mistake. Trace the conditions that controlled the assignment.

```sh
python3 -m chalkstep debug examples/buggy_award.chalk --suite examples/award.tests.json --case threshold < examples/decisions.txt
```

The [script](../examples/decisions.txt) intentionally ends with a failed case and exit status 1. It uses `until-branch` twice, then `decisions` to review the results.

```text
#10  pc=9  5:14  JZ 15  test=1  nonzero -> pc=10
#16  pc=16  5:1  JZ 20  test=0  zero -> pc=20
```

There are two distinct decisions on line 5.

1. At step 10, the short-circuit AND tests whether the assignment was completed. It consumes 1, so execution falls through to PC 10 to check the score.
2. At step 16, the outer if consumes 0 and jumps to PC 20, past the assignment. The previous value of awarded survives.

Type `why branch 16` to see the actual value that reached the second decision. The explanation includes a greater-than instruction comparing two values of 75. A strict comparison returns zero when its operands are equal. The specification includes the boundary, so compare this result with the same session using [award.chalk](../examples/award.chalk).

Now try the `unfinished` case on the correct program. `decisions` shows a zero at step 10. The next branch occurs at step 12. The skipped comparison supplied no data. `why branch 12` reports the literal zero emitted on the short-circuit path.

## Step numbers and PCs

Use the number after `#` with `why branch N`. It identifies an execution of a conditional jump. A PC identifies its location in the compiled program. Several executions can share one PC and have different inputs.

```sh
python3 -m chalkstep debug examples/gcd.chalk
```

Type `continue`, `decisions`, `why branch 47` and `why branch 65`. PC 10 tested the loop at steps 11, 29, 47 and 65. The final zero ended the loop. The other three tests continued it.

`decisions` lists up to ten recent decisions in execution order. Give it a count from 1 through 1,024 to change that window. `until-branch` respects breakpoints and watches. An earlier fault leaves the jump uncommitted. The decision's outcome is taken from the consumed condition, so distinct results remain visible even when a jump and its fallthrough share the same successor.

Try `rewind 65` to [return to the exact step](timeline.md) with its tested value still on the stack. Then type `step` to take the exit again.

## Embedding and limits

```python
from chalkstep import Machine, compile_source

vm = Machine(compile_source("input x; if x {}"), inputs={"x": -7}, history=32)
assert vm.run_to_branch() == "branch"
event, = vm.decisions()
assert event.outcome == "nonzero"
assert event.value == -7
assert event.zero_pc == event.nonzero_pc == vm.pc
result = vm.why(branch=event.step)
assert [n.op for n in result.nodes] == ["INPUT", "LOAD", "JZ"]
assert result.complete
```

These read-only queries use the same bounded [undo history](rewind.md) as [value provenance](why.md). Rewinding removes decisions on the discarded timeline, and restarting clears them. An evicted decision cannot be selected. If only an earlier producer has been evicted, the explanation is marked incomplete and the known operand remains visible. The Python VM defaults to zero history. Set a positive capacity to inspect prior decisions.

`why branch` follows the data consumed by one conditional jump. It does not claim that every earlier branch caused the current result. Compare the sequence of decisions with `why output 1` to see which values actually reached the first print.
