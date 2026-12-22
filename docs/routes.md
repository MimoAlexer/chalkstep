# Did this branch skip my instruction?

The [static guards](guards.md) describe paths through verified code. The debugger's `route` command connects those choices to committed steps on the current timeline. It reads retained history without changing the program or spending guest instructions.

## Observe a loop

```sh
python3 -m chalkstep debug examples/gcd.chalk < examples/routes.txt
```

The [script](../examples/routes.txt) runs Euclid's algorithm to completion. It asks about PC 14, the remainder calculation, then inspects the last loop guard.

```text
Retained visits  3  #15, #33, #51
Direct guards  1  retained decisions  4
  #11  JZ at pc=10  test=1  nonzero -> pc=11  visit #15  (HALT paths always)
  #29  JZ at pc=10  test=1  nonzero -> pc=11  visit #33  (HALT paths always)
  #47  JZ at pc=10  test=1  nonzero -> pc=11  visit #51  (HALT paths always)
  #65  JZ at pc=10  test=0  zero -> pc=24  bypassed  (HALT paths never)
```

Now `seek 66` discards the last nine steps. The final guard remains in history. Its observed result changes from **bypassed** to **pending** because this timeline has not yet halted. Its static classification remains **never** on paths to HALT. Use `why branch 65` to inspect the expression that produced zero.

## Observe an omitted write

```sh
python3 -m chalkstep debug examples/buggy_award.chalk --input score=75 --input completed=1
```

Type `continue`, `route 19`, then `why branch 16`. The store to the variable awarded had zero visits. The comparison of 75 with 75 returned zero at step 13. Step 16 used that zero to skip the assignment. Change the input to 76 for a run that reaches PC 19.

## What the report counts

* A visit means the target instruction committed. A breakpoint before the target and a failed attempt both have zero effect on its count.
* Each retained direct guard is paired with the **next** later visit to the requested PC, if any. That visit may occur on a later iteration. Multiple decisions can share it. The command makes no claim that the decision alone caused a later visit.
* With no later visit, a halted run reports `bypassed`. A paused or faulted run reports `pending`. The static classification beside it considers finite paths to HALT and ignores actual operands and runtime faults.
* The counts cover all retained steps. By default the report displays up to ten recent visits and ten recent decisions. Choose `route PC N` with N from 1 to 64. With an incomplete history, unobserved earlier visits are unknown.
* `route` takes an instruction address. The numbers after # are steps. They work with [seek](seek.md) and [branch explanations](decisions.md).

## Inspect the timeline from Python

```python
from pathlib import Path
from chalkstep import FlowGraph, Machine, compile_source

program = compile_source(Path("examples/gcd.chalk").read_text(encoding="utf-8"))
graph = FlowGraph(program)
vm = Machine(program, history=128)
vm.run()
report = graph.routes(vm, 14)
assert report["target_steps"] == [15, 33, 51]
assert report["decisions"][-1]["status"] == "bypassed"
vm.seek(66)
assert graph.routes(vm, 14)["decisions"][-1]["status"] == "pending"
```

Reuse the same compiled program object for the graph and machine. The scan walks the compact undo entries backwards once. It remembers the closest later target while it reads each decision.
