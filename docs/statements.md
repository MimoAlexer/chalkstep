# Read a loop one statement at a time

The stack machine executes 74 instructions to compute the [greatest common divisor](../examples/gcd.chalk). Those instructions form 17 statement visits. Start with three visits from inside the first iteration.

```sh
python3 -m chalkstep walk examples/gcd.chalk --statements --start 4 --count 3
```

| Visit | Instruction steps | Source | Changes |
| ---: | --- | --- | --- |
| 4 | 12–16 | `let remainder = a % b;` | Slot 2 receives 147 |
| 5 | 17–19 | `a = b;` | Slot 0 changes from 1071 to 462 |
| 6 | 20–24 | `b = remainder;` | Slot 1 changes from 462 to 147. Slot 2 leaves scope |

The cleanup at step 23 and the jump back to the guard at step 24 belong to visit 6. The next group starts at the next statement marker.

Run these commands to see the second iteration at three levels of detail.

```sh
python3 -m chalkstep walk examples/gcd.chalk --statements --start 8 --count 1
python3 -m chalkstep walk examples/gcd.chalk --start 30 --count 5
python3 -m chalkstep debug examples/gcd.chalk --start-step 33
```

Visit 8 covers steps 30–34. The [instruction view](walk.md) shows a pair of LOADs and a MOD. The [debugger](seek.md) is paused just before that MOD with 462 and 147 on the stack. Type `step` to calculate the next remainder.

## Grouping rules

* With `--statements`, `--start` selects a one-based visit. Without that flag it selects a one-based instruction. Both views charge the skipped prefix against the same instruction and output budgets.
* A visit starts at entry or an executed MARK. The next MARK begins another visit, even on the same source line. The last visit includes HALT. Assembly without an initial MARK gets a separate entry group. This also covers a program consisting only of HALT.
* Visits include inlined calls, assertions and jumps. The stack peak counts the full operand stack. Writes are grouped by slot in first-write order. Each summary records the incoming value, the final value and the number of writes. A slot can go from unset back to unset inside one visit.
* The full slot list appears in JSON. Text shows at most eight changed slots. Branches, call sites and prints have exact counts and up to four examples each in both formats. An unnamed SITE can occur in hand-written assembly.
* An interrupted visit has `partial=true` and records only completed instructions. A failed first instruction creates no visit. The fault is a separate record. An ordinary page ending just before a later fault reports `more`.

## Use the same data from Python

```python
from pathlib import Path
from chalkstep import compile_source, statement_walk

source = Path("examples/gcd.chalk").read_text(encoding="utf-8")
page = statement_walk(compile_source(source), start=4, count=3)
assert page["rows"][0]["writes"][0]["new"] == 147
assert page["rows"][-1]["writes"][1]["new"] is None
assert page["next_statement"] == 7
assert page["next_step"] == 25
```

Use `next_statement` to request the next group page. Use `next_step` to switch to a raw instruction page at the very same position. Both are null when the run stops.
