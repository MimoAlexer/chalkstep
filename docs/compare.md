# Find an input where two programs disagree

Two award programs differ by one comparison. Can you find an input that exposes the difference without reading the source first?

```sh
python3 -m chalkstep compare examples/award.chalk examples/buggy_award.chalk --range score=0..100 --range completed=0..1
```

The domain contains every integer score from 0 through 100, paired with two possible values for completed. The first disagreement produces the following report.

```text
different  pairs=153/202  steps=5507
Reproduce with --input completed=1 --input score=75
output[0]  left 1  right 0
```

Repeat the two runs with the reported inputs. Use `--break 5` to pause on the comparison.

```sh
python3 -m chalkstep debug examples/award.chalk --input completed=1 --input score=75 --break 5
python3 -m chalkstep debug examples/buggy_award.chalk --input completed=1 --input score=75 --break 5
```

In each session use `continue`, `list`, `next` and `continue` as needed. The [first program](../examples/award.chalk) accepts exactly 75 points. The [second program](../examples/buggy_award.chalk) requires more than 75. The [example suite](../examples/award.tests.json) records this threshold as a regression test.

Add `--save-case threshold.tests.json` to [save the completed left run](record.md). This creates a new lesson document only if the programs differ.

## Define the experiment

Both programs must declare the same input names, in any order. Supply one inclusive `--range NAME=FIRST..LAST` per input. Use `--range NAME=VALUE` to hold an input fixed. A program without inputs has one case. The complete product must fit within 4,096 combinations. Endpoint checks and product size calculations precede materialization, even for ranges that span both signed 64-bit extremes.

The search tries inputs in order of increasing sum of absolute values. For ties, visit input names in alphabetical order and compare each value's magnitude, preferring a positive value to its negative counterpart. This order is independent of declaration order and flag order. The first differing pair is minimal under this rule within the given ranges.

Use `--bytecode` when both files are saved programs. Use `--optimize` to simplify both source programs. Either input file may be `-` for stdin. A program is compiled once, and a fresh execution state is used for each input row.

## Interpret the result

| Status | Exit | Evidence |
| --- | ---: | --- |
| agree | 0 | Every pair completed with matching observations within this domain |
| different | 1 | A pair completed with distinct observations, and its input is reported |
| inconclusive | 3 | A per-run or shared budget prevented the next pair from completing |

Invalid source also returns 1 and reports the language error. Invalid ranges and I/O errors return 2. With `--json`, the comparison report includes status, total cases, completed pairs and charged instructions. A mismatch also supplies the inputs and a difference object. An inconclusive result identifies the input, side and exhausted budget.

By default, two successful runs agree when they print the same sequence of integers. `--globals` also checks every final name and value. Two runtime faults agree if their phase and message match, even when they occurred at different positions. A failed program releases no partial stdout. A fault and a successful run always differ. Timings and instruction counts can vary between agreeing programs.

The default per-run limit is 100,000 committed instructions, with 1,000,000 shared across both programs and all rows. Use `--limit` and `--total-limit` to choose budgets. The left program runs first on each row. If either limit interrupts a run, the checker stops before drawing a conclusion about that pair. A completed search says nothing about inputs outside the selected ranges.

## Embed a comparison

```python
from chalkstep import compare_programs, compile_source

left = compile_source("input n; print n >= 3;")
right = compile_source("input n; print n > 3;")
report = compare_programs(left, right, {"n": (-5, 5)})
assert report["status"] == "different"
assert report["inputs"] == {"n": 3}
assert report["difference"] == {"field": "output[0]", "left": 1, "right": 0}
```

Use a dictionary of inclusive integer pairs, including `(value, value)` for a fixed input. The optional keyword arguments are `include_globals`, `capture`, `limit` and `total_limit`. A reported difference identifies a concrete behavior to investigate. Decide which result is correct from the exercise specification.
