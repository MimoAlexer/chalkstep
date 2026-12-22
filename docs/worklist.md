# Follow the verifier's worklist

Use this view to see how the verifier learns what must be true at each
instruction. The verifier checks both outgoing edges of a conditional
jump. It does not execute the program or know which edge a particular
integer input will take.

## Two paths, one join

```sh
python3 -m chalkstep check examples/converge.csa --asm --worklist
```

In [the listing](../examples/converge.csa), PC 2 tests the flag. One path
stores 7 in slot 1. The other path skips that store. Both reach PC 9 with
an empty stack.

1. PC 5 reaches the join first. It records slots 0 and 1 as initialized
   and adds PC 9 to the queue.
2. PC 8 then reaches the join with only slot 0. The intersection leaves
   slot 0 guaranteed. The log says `narrow  removed=[1]`.
3. PC 9 is already waiting, so it needs no duplicate queue entry. When
   its turn comes, it carries the revised facts. The later LOAD reads
   slot 0 safely.

The program passes verification. Each of its thirteen instructions is
processed once. The order in the queue differs from source order.

## Why a previously safe read fails

```sh
python3 -m chalkstep check examples/bad_scope.csa --asm --worklist --start 7 --count 4
```

This command intentionally exits 1. In [the loop](../examples/bad_scope.csa),
the first visit to LOAD at PC 3 has slot 0 available. CLEAR at PC 5
removes it. The jump at PC 6 narrows the facts for PC 2, which must now
be queued again. Processing PC 2 removes slot 0 from PC 3's incoming
facts too. The second attempt to verify PC 3 rejects the read.

For a different failure, try the [bad join](../examples/bad_join.csa).
The two incoming stack heights disagree, so there is no legal merge.
The [failure report](failures.md) also gives complete static routes.

## Read a row

`h` is stack height. `slots` lists the zero-based slots guaranteed to
have values. `waiting` shows up to eight queued addresses immediately
after removing the current PC and before adding its successors. The
transfer shows how the current instruction changes height and bindings.
An instruction rejected before transfer has no outgoing facts.

| Edge action | Meaning |
| --- | --- |
| `new` | This path discovers the target |
| `stable` | The new path preserves all existing guarantees |
| `narrow` | Intersection removes one or more formerly guaranteed slots |
| `conflict` | The heights disagree and verification fails |

The `queued` label means this edge actually appended a waiting PC.
A stable edge never appends one. Narrowing schedules another visit
only when the target is absent from the queue.

Use `--json` for exact source offsets, waiting counts, edge facts and
whether a target was appended. `--start` selects a one-based **worklist
visit**, distinct from an instruction address and a runtime step.
`--count` retains up to 256 visits. Verification always continues after
that page. The summary counts cover the complete check, including any
failure outside the requested page.

## Embed the observation

```python
from pathlib import Path
from chalkstep import VerificationError, VerificationLog, assemble

trace = VerificationLog(start=9, count=2)
text = Path("examples/bad_scope.csa").read_text(encoding="utf-8")
try:
    assemble(text, log=trace)
except VerificationError as error:
    assert error.pc == 3
    data = trace.report()
    assert [row["pc"] for row in data["rows"]] == [2, 3]
    assert data["edges"]["narrow"] == 2
```

Pass a log to `verify`, `assemble`, `loads`, `unpack` or `decode_program`.
The same class is available in the [small engine ZIP](core.md).
Each verifier call resets its log. A format error caught before the
verifier starts leaves the log untouched. A fresh log has `started`
false. The data returned by `report()` is a separate copy.

On the CLI, `check` handles source or assembly and `verify` reads JSON
or binary bytecode. Neither command executes instructions or hands a rejected program
back to the caller. Omit `--worklist` for the usual compact response.
