# Which work can the compiler do early?

Run `python3 -m chalkstep optimize examples/discount.chalk`. This report compares two compilations without executing the program. Each rewrite names the source operator and its exact position.

```text
Instructions  55 -> 38    max stack  5 -> 3    rewrites  6
7:23       identity        *   -> left operand
7:34       constant        -   -> 5
7:44       constant        +   -> 6
7:39       constant        *   -> 30
7:49       constant        /   -> 15
10:10      short-circuit   ||  -> 1
```

Look at [the loop body](../examples/discount.chalk). The product of two constant differences and sums can be calculated once. The product of a changing integer and one can use the original integer. Each remaining execution of the loop needs fewer stack operations.

```sh
python3 -m chalkstep run examples/discount.chalk --input items=1000 --optimize
python3 -m chalkstep disasm examples/discount.chalk --optimize
python3 -m chalkstep compile examples/discount.chalk --optimize -o discount.chb
python3 -m chalkstep exec discount.chb --input items=1000
python3 -m tools.compare
```

Both runs print 7507500. The optimizer is off by default. Use `--optimize` on source commands when you want to inspect its effects. It cannot be combined with the tree walker, assembly input or a precompiled artifact.

## Four rules

1. **Constant evaluation.** Fold a literal-only expression when the checked operation succeeds. Leave a potential fault at its original runtime location. For instance, `1 / 0` must remain a runtime error if reached.
2. **Short circuits.** A false left operand of AND yields zero. A true left operand of OR yields one. These rules can remove the skipped right-hand side. All names are checked before optimization, even in a skipped expression.
3. **Integer identities.** Preserve the evaluated operand in expressions such as `x + 0`, `x - 0`, `1 * x` and `x / 1`. Do not erase `x` from `0 * x` because x might be a calculation that fails.

4. **Constant propagation.** When a let initializer simplifies to a literal and that binding has no assignment anywhere in the program, replace its subsequent reads with that literal. See [the loop example](propagation.md).

The original source text, declaration slots and statement markers survive the pass. Function arguments stay eager. A short circuit can remove an entire unused call, including its SITE. The compiler simplifies each reached function body once and reuses that syntax at each call. A folded literal points to its root operator. Simplifying an identity retains the surviving operand's original positions. Statement breakpoints continue to work, while PCs, stack depth, branch coverage and instruction counts may change. A fixed instruction budget can be sufficient for one version and too small for the other.

## Compare two verified programs in Python

```python
from chalkstep import Machine, compare_optimization

comparison = compare_optimization("input x; print x * 1 + 6 * 7;")
for program in (comparison.original, comparison.optimized):
    assert Machine(program, inputs={"x": 1}).run().output == (43,)
print(comparison.render())
```

`compare_optimization` resolves the tree once, lowers both forms and verifies each. The `rewrites` tuple and `report()` dictionary expose the transformations. For normal execution, `compile_source(..., optimize=True)` produces only the optimized version.

## One workload

For Chalkstep 1.37.0 with CPython 3.12.16 on shared Linux x86-64, one run of `python3 -m tools.compare` gave the following results for 1,000 items. The benchmark alternates run order, excludes compilation and VM construction, warms up each version once, and checks every output.

| Version | Executed instructions | Median of 11 runs | Range |
| --- | ---: | ---: | ---: |
| Original | 28,028 | 18.930 ms | 17.520–38.373 ms |
| Optimized | 18,025 | 11.311 ms | 10.636–17.491 ms |

The instruction reduction is deterministic for this example. Timings vary with the machine and workload. Many programs have no simplifications.
