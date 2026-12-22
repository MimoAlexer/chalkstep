# Reuse a known value across statements

A wall has a variable number of rows. Each row holds three square tiles, five units on each side. The [program](../examples/tiles.chalk) names those dimensions and computes a running total. Which calculations depend on the input?

```sh
python3 -m chalkstep optimize examples/tiles.chalk
python3 -m chalkstep run examples/tiles.chalk --input rows=1000
python3 -m chalkstep run examples/tiles.chalk --input rows=1000 --optimize
python3 -m chalkstep crosscheck examples/tiles.chalk --range rows=-2..100
```

Both runs print 75000. The comparison checks 103 inputs. Two negative row counts trigger the same assertion at line 3 in all three executions.

| Measure | Ordinary | Optimized |
| --- | ---: | ---: |
| Bytecode instructions | 49 | 43 |
| Maximum operand stack | 3 | 2 |
| Steps at 1,000 rows | 24,030 | 20,028 |

The compiler can evaluate `2 + 3` once. It then knows `edge` is 5 everywhere the declaration is visible. Its two reads on line 9 become constants. The multiplication becomes 25, so the compiler can also reuse that value for `area` on line 10. Multiplication by `across` becomes 75.

Inspect the loop body with `disasm` or step through it yourself.

```sh
python3 -m chalkstep disasm examples/tiles.chalk --optimize
python3 -m chalkstep debug examples/tiles.chalk --input rows=2 --optimize --break 10
```

Type `continue`, `value area` and `code`. The local value is still visible. Its declaration and scope cleanup remain in the program. The optimized addition now reads total and pushes 75. The instruction counts differ by two fixed steps and four more per iteration.

## Why propagation is conservative

* Resolution gives each declaration a unique slot. The compiler checks the entire program for assignments to each slot, including writes in nested scopes, skipped branches and loop bodies. Any assignment to a slot excludes it from propagation. A later assignment could change what an earlier statement sees on the next iteration.
* A let binding is eligible only after its initializer simplifies to a literal. Inputs and function parameters vary at runtime. An inner declaration can shadow an outer constant without changing its value. The initializer of a shadowing declaration still reads the outer slot.
* If arithmetic would fail, the [optimizer](optimization.md) preserves the runtime operation and its original span. Arguments to an executed call remain eager. A branch known to be skipped can be removed only after the entire source has passed static checks.
* The `propagate` entry in the rewrite log points to the replaced read. The generated PUSH carries that position unless a larger expression folds. The debugger's value history follows the final bytecode. Use the ordinary compiler to inspect the original reads.

## Verify the accounting in a host

```python
from pathlib import Path
from chalkstep import Machine, compare_optimization

source = Path("examples/tiles.chalk").read_text(encoding="utf-8")
pair = compare_optimization(source)
args = {"rows": 1000}
a = Machine(pair.original, inputs=args).run()
b = Machine(pair.optimized, inputs=args).run()
assert a.output == b.output == (75000,)
assert a.globals == b.globals
assert a.steps - b.steps == 4002
```
