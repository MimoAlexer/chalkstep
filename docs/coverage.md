# Find missed branches

Consider the condition in [award.chalk](../examples/award.chalk).

```text
if completed && score >= 75 {
    awarded = 1;
}
```

A student who has not completed the assignment cannot earn an award, even with a score of 100. How much of the program does that single case exercise?

```sh
python3 -m chalkstep profile examples/award.chalk --input completed=0 --input score=100
```

The report shows five of six statements and two of four branch outcomes. It misses the assignment inside the block. It also misses a right-hand comparison because the left side of AND is false.

Add two cases, one completed assignment under the threshold and one above. The [three-case file](../examples/awards.jsonl) now exercises both outcomes at both tests.

```sh
python3 -m chalkstep profile examples/award.chalk --cases examples/awards.jsonl --require-complete
```

```text
Runs completed  3/3    Instructions  59    Peak stack  2/2
Statements  6/6    Branch outcomes  4/4
```

The AND test saw zero once and a nonzero value twice. The if test saw zero twice and a nonzero value once. The difference reveals exactly when evaluation stopped early.

Can you exercise all four outcomes with just two rows? The [coverage search exercise](cover.md) finds such a pair and shows a limitation of branch coverage.

## Counters

Each executed MARK counts as a visit to one statement. SITE also counts as a source stop. When a function is called from two different places the report includes two separate sites on its header line, one per inlined copy. A loop header gets one final visit when its condition becomes false. A MARK can be visited even if the statement later faults. Two statements on the same line have separate counters.

Every JZ has two outcomes. The profiler checks the value popped by the instruction, so an empty block with identical successors can still have both outcomes covered. Short-circuit operators contribute their own branches. There is no attempt to prove whether an unvisited outcome is feasible. For example, a constant guard of one will never exercise its zero outcome.

The observed stack peak measures committed states in this run. The static bound comes from the verifier across all structurally possible paths. Counts describe VM work. To measure elapsed time separately, run the [benchmark](measurements.md).

## Aggregate reports

Add `--json` for a single machine-readable report. It includes `summary`, source-mapped `statements` and `branches`, per-opcode totals, per-slot reads, writes and clears, `pc_hits` indexed by bytecode address, and a list of case `errors`. A fault contributes only its committed prefix. An invalid input never starts a run. The command prints the report in place of program output.

Use `--bytecode` to profile a saved artifact. For batch coverage use `--cases FILE` and the same limits as [batch execution](inputs.md). For one run repeat `--input` for each declared name. `--require-complete` exits with status 3 if any statement or conditional outcome remains unvisited, or if no run started. Language, execution or case failures take precedence with status 1. Usage and I/O errors use 2.

## Python example

```python
from chalkstep import Batch, Profile, compile_source

program = compile_source("input n; if n { print n; }")
profile = Profile(program)
batch = Batch(program, profile=profile)
assert batch.execute({"n": 0}).output == ()
assert not profile.report()["summary"]["complete"]
assert batch.execute({"n": 8}).output == (8,)
assert profile.report()["summary"]["complete"]
print(profile.render())
```

A Profile is tied to one immutable Program object. Use `profile.run(inputs=...)` for an individual execution, or `profile.measure(machine)` with a fresh or restarted machine for the same program. The profiler accumulates counters and discards each trace event immediately. Its stored counters scale with code size, independently of the number of loop iterations.
