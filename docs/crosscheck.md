# Cross-check a compiler change

Run the same source through three execution paths and compare the behavior over a finite input range.

```sh
python3 -m chalkstep crosscheck examples/stack.chalk
python3 -m chalkstep crosscheck examples/shares.chalk --range amount=-20..20 --range parts=-3..3
python3 -m chalkstep crosscheck examples/divide.chalk --range numerator=-2..2 --range denominator=-2..2
```

The first command uses one program with no inputs. The tree walker visits six expression and statement nodes. The ordinary VM commits eight instructions. Constant folding reduces the optimized run to four instructions. All three print 1.

```text
agree  matched=1/1  normal=1  matching faults=0
tree visits=6  VM steps=8  optimized steps=4  total=18
```

The [shares example](../examples/shares.chalk) guards a division. All 287 input pairs complete. The [unguarded example](../examples/divide.chalk) has 25 pairs. Five have denominator zero. Every engine must report the same fault at the same operator in those five cases. A matching fault contributes to agreement and is counted separately.

## What gets compared

1. The independent reference interpreter uses the parsed tree and lexical dictionaries.
2. The ordinary compiler writes a program to JSON. The checker reloads it, verifies it and runs it on the stack machine.
3. The optimizing compiler writes the compact binary form. The checker decodes, verifies and executes that program too.

The checker first compares each reloaded program to its original representation. Each input starts with fresh execution state. A normal result must match every printed integer in order and every final global. On failure the engines must agree on earlier printed values, the diagnostic phase, message and exact source span. A stopped VM may still have local bindings on its stack of scopes, so only normal completions compare final bindings.

An agreement establishes behavior for the tested inputs. The paths share parsing and name resolution, so a parser error can affect all three. Use [tests with independent expected answers](lessons-runner.md) to check a specification. Use [compare](compare.md) for two different programs.

## Read the outcome

Supply one `--range name=first..last` for each input. A single fixed integer uses `--range name=value`. The inclusive product can contain at most 4,096 combinations. The search visits smaller total absolute input magnitudes first, with stable ties. It stops at the first disagreement or incomplete run.

* `agree` returns 0. The report includes normal and faulting counts plus the first matching fault, if any.
* `different` returns 1. The report gives the input, first disagreeing engine, the field that differed and both observed values. Source errors also return 1.
* `inconclusive` returns 3. A budget stopped one of the three paths, so the current input has no verdict. Usage and file errors return 2.

The `--limit` option bounds one run in its own units. A reference visit and a VM instruction are different operations. Since 1.47 the tree walker charges one visit for entering each block, including an empty block. This bounds the work in loops full of nested braces. The VM can omit those braces completely. `--total-limit` bounds the sum of visits and committed instructions across all runs. `--output-limit` separately limits each run's print count. A budget failure never counts as a matching runtime fault. Try `--total-limit 17` on the stack example to interrupt the final engine just before HALT.

## Embed the checker

```python
from chalkstep import crosscheck

report = crosscheck("input n; print n; print 12 / n;", {"n": (-2, 2)})
assert report["status"] == "agree"
assert report["matched"] == 5
assert report["faults"] == 1
assert report["first_fault"]["printed"] == 1
```

The return value is the same structured report as `--json`. The range checker is part of the full package. The [small engine ZIP](core.md) includes the individual interpreters for hosts that supply their own input loop.
