# Trace a loop in a table

Euclid's algorithm replaces each pair with the old divisor and the
remainder. To see the state before every test, use the
[GCD example](../examples/gcd.chalk).

```sh
python3 -m chalkstep walk examples/gcd.chalk --at 4 --value a --value b --value "a % b"
```

| Hit | Upcoming step | PC | a | b | a % b |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 7 | 6 | 1071 | 462 | 147 |
| 2 | 25 | 6 | 462 | 147 | 21 |
| 3 | 43 | 6 | 147 | 21 | 0 |
| 4 | 61 | 6 | 21 | 0 | ! |

On hit four, the watch expression tries to take a remainder with zero.
That cell gets an exclamation mark and a diagnostic. The program itself
sees a false loop condition, exits safely and prints 21 in 74 steps.
Try `--value "b ? a % b : -1"` to supply a value on the last row.

To step through the third visit yourself, use the upcoming step.

```sh
python3 -m chalkstep debug examples/gcd.chalk --start-step 43
```

## Which state is sampled

* Supply one to eight [read-only expressions](conditions.md) with
  `--value`. Quote expressions containing spaces or shell operators.
  For a leading minus, use `--value=-a`. The frontend rejects assignments,
  calls and unknown names before the first instruction runs.
* A hit is an ordinary **line breakpoint**, before a statement or inlined
  function marker. The `col` column distinguishes several statements
  beginning on the same line. A parameter may hide a caller's variable.
* An identifier declared elsewhere in the program can be out of scope at
  a hit. The cell then reports a missing binding. Only that cell fails.
  The guest's own faults and budget stops end the table with status 1.
* Use `--start` and `--count` for pages of one to 256 rows. The VM runs
  from the beginning up to the next unreported hit, a fault or a halt.
  A page has a continuation only if another hit actually occurred.
  The VM budget covers the skipped prefix and this lookahead.
  Probes run only for displayed cells, on separate bounded machines.

Try a [loop invariant](invariant.md) to test a relationship on every visit across many inputs.

## Python hosts

```python
from pathlib import Path
from chalkstep import compile_source, trace_table

text = Path("examples/gcd.chalk").read_text(encoding="utf-8")
program = compile_source(text)
page = trace_table(program, 4, ("a", "b"), count=2)
assert [row["values"] for row in page["rows"]] == [[1071, 462], [462, 147]]
assert page["next_hit"] == 3 and page["next_step"] == 43
```

The dictionary matches the `--json` format. In each row, `values` follows
the requested column order. A failed cell is null and has an entry in
`errors` with a zero-based expression index and half-open character
offsets inside that expression. Program source offsets are separate.
The total `hits` includes any lookahead. The `steps` count includes only
committed guest instructions. `next_step` can be passed to the debugger
with the same inputs and optimization settings.
