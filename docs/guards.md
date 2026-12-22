# Which choice can skip this instruction?

The [score example](../examples/buggy_award.chalk) leaves `awarded` at zero when a score of 75 should qualify. Start at PC 19, the STORE that would change the value. You can answer the first question without running any guest instructions.

```sh
python3 -m chalkstep disasm examples/buggy_award.chalk
python3 -m chalkstep explain examples/buggy_award.chalk 19 --guards
python3 -m chalkstep explain examples/buggy_award.chalk 19 --branch 16
```

The conditional jump at PC 16 consumes the result of the test on line 5. Its two outcomes lead to different routes.

```text
From JZ at PC 16
  zero -> PC 20  never
    avoid  16 -> 20 -> 21 -> 22 -> 23
  nonzero -> PC 17  always
    visit  16 -> 17 -> 18 -> 19 -> 20 -> 21 -> 22 -> 23
```

A zero result bypasses the STORE. A nonzero result reaches it. Run the [failure explanation](feedback.md) to see why the actual test at the threshold produced zero.

## A path that sometimes reaches the target

In [the two-input listing](../examples/either.csa), a zero on either input is enough to print 42. A nonzero first input leaves the choice open.

```sh
python3 -m chalkstep explain examples/either.csa 9 --asm --branch 3
python3 -m chalkstep walk examples/either.csa --asm --input first=1 --input second=0
python3 -m chalkstep walk examples/either.csa --asm --input first=1 --input second=1
```

The first walk prints 42. The second prints nothing. Static analysis shows both a visiting route and an avoiding route after the first nonzero test.

| Classification | Finite paths from this successor to a HALT |
| --- | --- |
| `always` | At least one path exists, and every path visits the target |
| `sometimes` | One path visits and another bypasses the target |
| `never` | Paths exist and none visits the target |
| `no-exit` | No such path exists |

A direct guard is a JZ with one `always` side and one `sometimes` or `never` side. In control-flow terminology the target postdominates one successor and can be avoided on an exiting path from the other. The field `guaranteed_by` identifies the first side. The other can still reach the target if it is classified as `sometimes`.

The analysis uses verified graph edges, including both outcomes of a conditional jump. It ignores actual input values, arithmetic faults and paths that run forever. A finite path is a structural possibility. It may be impossible to realize with actual integers. When the target is the selected branch itself, the first PC is context. The condition concerns **returning** to it after the chosen edge.

## Query from Python

```python
from pathlib import Path
from chalkstep import FlowGraph, assemble

program = assemble(Path("examples/either.csa").read_text(encoding="utf-8"))
facts = FlowGraph(program).guards(9, branch=3)
assert facts["selected"]["nonzero"] == "sometimes"
assert facts["paths"]["nonzero"]["visit"] == [3, 4, 5, 7, 8, 9, 10]
assert facts["paths"]["nonzero"]["avoid"] == [3, 4, 5, 6, 10]
```

The report includes the target's classification from entry, the list of direct guards and optional details for any selected JZ. A null path indicates that no such route exists. Use `--json` for full PC arrays. Text abbreviates long paths and lists at most twenty direct guards. The command also accepts [saved bytecode](bytecode.md) with `--bytecode`.

Use the debugger’s [route command](routes.md) to compare these static outcomes with actual visits on the current timeline.

## How the routes are found

Three reverse breadth-first searches walk the [control-flow graph](flow.md). The first starts at every HALT. The second starts at the target. The third starts at every HALT with the target removed. A route through the target needs a path to it and a path from it to a HALT. An avoiding route uses the third search. The searches store one next hop per PC. They use linear time and space in the graph size. Only the selected branch needs complete path arrays.
