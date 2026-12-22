# Test a proposed loop invariant

An invariant is a relationship you expect to hold whenever the program
reaches a point. The [tile calculator](../examples/tiles.chalk) adds
three tiles of area 25 for every completed row. At line 8, before the
next loop test, the total should be 75 times the number of completed rows.

```sh
python3 -m chalkstep invariant examples/tiles.chalk 8 "total == row * 75" --range rows=0..10
```

All eleven executions halt normally. The checker observes 66 tests,
including the final test that exits each loop. This is evidence over
the selected finite inputs. It does not establish a universal proof.

## Find a counterexample you can reopen

Try a tempting second rule. If the loop is still checking whether there
are more rows, must the number already processed be strictly smaller?

```sh
python3 -m chalkstep invariant examples/tiles.chalk 8 "row < rows" --range rows=1..10 --save-session stop.json
python3 -m chalkstep resume stop.json
```

The first command exits 1 and creates a new file. For one requested
row, the second visit already has `row = 1`, `rows = 1` and `total = 75`.
The proposed rule fails immediately before the terminating check.
In the debugger, enter these commands.

```text
state
value row < rows
why total
continue
quit
```

The comparison is false. Continuing prints 75. Replace `<` with `<=` to
check the revised boundary. [Trace tables](table.md) can also list all
visits for a fixed input.

## Results

| Status | Exit | Meaning |
| --- | ---: | --- |
| `holds` | 0 | Every run completed, one or more visits occurred and all checked values were nonzero |
| `counterexample` | 1 | A reached predicate evaluated to zero |
| `undefined` | 1 | A reached predicate failed, for example on an unavailable name or zero divisor |
| `fault` | 1 | The program itself raised a runtime error |
| `inconclusive` | 3 | A step, output or predicate budget interrupted the grid |
| `unreached` | 3 | The full grid completed with no visits to this line |

Supply a statement or function-entry line. Every matching marker counts,
including multiple statements on one line. An invalid line or malformed
[read-only expression](conditions.md) is a usage error. Expressions cannot
assign variables or call functions. Each expression runs on a separate
bounded machine. No guest source is rewritten.

Use one `--range` per input. A single value such as `--range rows=4`
is allowed. A program with no inputs runs once. The checker uses the
[comparison grid](compare.md) order and stops at the first problem.
The maximum grid has 4,096 points. The default guest budgets are 100,000
instructions per run and 1,000,000 overall. Adjust them with `--limit`
and `--total-limit`. The per-execution print ceiling is optional.
`--max-checks` bounds predicate evaluations separately, with a default
of 10,000 and a maximum of 65,536.

Use `--json` for the complete result. A stopped session is written only
for a false or undefined predicate or a guest runtime fault. An existing
destination is never overwritten. The session stores the exact compiled
program, inputs and breakpoint for [validated replay](sessions.md).
A failure in the observed rule leaves the guest untouched at that marker.
The report includes the rule itself. Keep it to remember what you asked.

## Python hosts

```python
from pathlib import Path
from chalkstep import check_invariant, compile_source, restore_session

program = compile_source(Path("examples/tiles.chalk").read_text(encoding="utf-8"))
report = check_invariant(program, 8, "row < rows", {"rows": (1, 10)}, session=True)
assert report["status"] == "counterexample"
assert report["witness"]["hit"] == 2
vm = restore_session(report["session"])
assert vm.inspect("row < rows") == 0
assert vm.run().output == (75,)
```

`completed` counts normal halts and `observed_cases` counts inputs that
reached the selected line. `checks` includes a failed or undefined test.
`steps` counts committed guest instructions across all executions.
A witness refers to the first stopped run. Its `step` is the pending
instruction number within that run and `hit` counts visits to the line.
At a program fault the faulting opcode can be on a different line.
