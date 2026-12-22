# Explain a verification failure

An assembly program can have a legal instruction at every address and still use the stack incorrectly. Examine the two paths in the [bad join](../examples/bad_join.csa).

```sh
python3 -m chalkstep check examples/bad_join.csa --asm
python3 -m chalkstep check examples/bad_join.csa --asm --json
```

The verifier rejects PRINT at PC 8. The first route arrives with nothing to print. The second arrives with one value.

```text
  static path 1  height 0
    PCs  0 -> 1 -> 2 -> 3 -> 4 -> 7 -> 8
  static path 2  height 1
    PCs  0 -> 1 -> 2 -> 3 -> 4 -> 5 -> 6 -> 8
```

The paths diverge at the conditional jump at PC 4. On the first path PC 7 is a MARK, which pushes nothing. In a copy, replace that MARK with `PUSH 0`. Both routes now enter PRINT at height one. You can use `check --asm` while editing without creating a bytecode file.

For the order in which facts reach each instruction, use [the worklist view](worklist.md).

## A variable disappears on the second visit

```sh
python3 -m chalkstep check examples/bad_scope.csa --asm
```

In [this loop](../examples/bad_scope.csa) the verifier sees a STORE before the first LOAD at PC 3. Later it reaches CLEAR at PC 5. The jump at PC 6 returns to PC 2 with the slot empty.

```text
  static path 1  height 0, slot 0 unset after CLEAR at pc 5
    PCs  0 -> 1 -> 2 -> 3 -> 4 -> 5 -> 6 -> 2 -> 3
```

Try replacing `CLEAR 0` with two separate lines, `PUSH 0` then `STORE 0`. The next LOAD reads a defined zero and the loop exits. An unset slot and a slot containing zero have different meanings.

## Read the proof in a host

```python
from pathlib import Path
from chalkstep import VerificationError, assemble

source = Path("examples/bad_scope.csa").read_text(encoding="utf-8")
try:
    assemble(source)
except VerificationError as problem:
    assert problem.kind == "uninitialized"
    route, = problem.paths
    assert route.pcs[-1] == problem.pc == 3
    assert route.initialized[3] is True
    assert route.initialized[-1] is False
```

The exception is a `ChalkError` with phase `verify`. Its `evidence()` method gives the same data as the `evidence` field of a failing `check --json` or `verify --json` report. Each path includes aligned arrays of PCs, opcode names, one-based source lines and stack heights on **entry**. For a missing slot, `initialized` tracks that single slot along the path. Other kinds set it to null.

| Kind | What the path demonstrates |
| --- | --- |
| `merge` | Two incoming edges disagree on the same target height |
| `underflow` | The final instruction needs more operands than it has |
| `nonempty` | A MARK or HALT would receive a nonempty stack |
| `overflow` | The final push would exceed the VM's stack capacity |
| `uninitialized` | A LOAD reaches a slot without a current value |

A static route follows the verifier's graph. Both outcomes of JZ are possible even if an earlier instruction pushed a constant. An arithmetic fault or an impossible branch can keep that route from occurring at runtime. The verifier never executes rejected code.

The normal verifier builds the graph once and uses its ordinary worklist. Only on a dataflow failure does it run a breadth-first search. A slot search distinguishes two states per PC, set and unset. This allows the loop example to revisit the same address without enumerating all combinations of other slots. At a bad merge it follows compatible heights to one predecessor and keeps the conflicting final edge.

When a saved program fails validation at a known instruction, the diagnostic carries its embedded source map even if decoding exits before returning a program. The line, column and caret refer to this source. A malformed container or invalid source span can have no trustworthy location.

Text abbreviates paths longer than twelve PCs. The structured report keeps every step. Structural errors such as a missing label, invalid operand or unreachable instruction have no dataflow path. Successful JSON checks summarize the instruction and slot counts, input names, maximum stack height and frame count.
