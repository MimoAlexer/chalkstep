# Find the first differing instruction

Two programs print different values on the same input. Compare their stack effects one transition at a time.

```sh
python3 -m chalkstep trace-diff examples/award.chalk examples/buggy_award.chalk --input score=75 --input completed=1
```

The first twelve steps match. The comparison at line 5 differs. This intentional mismatch returns status 1.

```text
different  effects  matched=12  step=13
Changed fields  after
  #10  JZ | JZ  stack=[]
  #11  LOAD | LOAD  stack=[75]
  #12  PUSH | PUSH  stack=[75, 75]
left  examples/award.chalk
    pc=12  GE  @5:23  [75, 75] -> [1]  next=13
right  examples/buggy_award.chalk
    pc=12  GT  @5:23  [75, 75] -> [0]  next=13
```

The left program accepts equality. The right program requires a higher score. Later instructions branch and print different answers, but the values first diverge at step 13. Try `walk` with `--start 10 --count 7` and the same two input flags on each file to [inspect the surrounding instructions](walk.md).

To pause before the comparison, start the debugger at the reported [step number](seek.md).

```sh
python3 -m chalkstep debug examples/buggy_award.chalk --input score=75 --input completed=1 --start-step 13
```

Type `preview`, `step` and `why stack 0`. Both operands were 75. The strict comparison produced 0.

## Change the input

* With `--input score=76`, both comparisons leave 1. The default mode reports agreement for all 23 transitions. Add `--instructions` to see the different opcodes at step 13.
* With `--input completed=0`, the program skips the comparison entirely. Both modes agree for the 16 executed steps.
* If you need to **find** an input that changes the final output, use [compare](compare.md) first. A different intermediate state need not lead to a different final result.

## Which differences count

The default aligns by one-based committed step and compares stack contents before and after, recorded slot writes, printed values and the next PC. A write includes the numeric slot, previous value and new value. Variable spellings and source labels or offsets do not affect equality. The optional `--instructions` mode also compares the current PC, opcode and operand. Both modes ignore differences in unexecuted code unless they affect one of these fields.

A matching fault must occur on the same attempted step with the same diagnosis and incoming stack. The matching count then excludes that uncommitted attempt. If either side reaches its per-run instruction or print cap, the comparison is inconclusive. A HALT commits and counts as a step.

Use `--context N` to retain up to 16 preceding matched pairs. The default is three. Use zero to keep just the current pair. This bounds trace storage independently of run length. Every machine still owns its ordinary output buffer. Use `--output-limit N` to cap it separately.

Both files must declare the same input names. Use `--asm` for two assembly listings, `--bytecode` for two saved programs in either format, or `--optimize` to simplify both source programs. One input can be `-` for stdin. Exit statuses are 0 for agreement, 1 for disagreement or invalid programs, 2 for file or usage problems, and 3 for a limit.

## Use the host report

```python
from chalkstep import compile_source, trace_diff

left = compile_source("print 7 - 1;")
right = compile_source("print 7 + 1;")
report = trace_diff(left, right, context=1)
assert report["step"] == 4
assert report["current"]["left"]["after"] == [6]
assert report["current"]["right"]["after"] == [8]
```

Use `--json` for the same report on the command line. Each `context` entry is a matched pair of [trace events](traces.md). The `current` pair is the first difference, terminal event or interrupted attempt. A failed attempt carries an `error` with the original source location and the unchanged incoming stack.
