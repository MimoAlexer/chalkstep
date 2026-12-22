# Can a wrong program pass a suite with full coverage?

Yes. Try finding inputs that exercise every statement and both outcomes of every conditional jump in [the buggy award program](../examples/buggy_award.chalk).

```sh
python3 -m chalkstep cover examples/buggy_award.chalk --range score=0..100 --range completed=0..1 -o selected.jsonl
```

The tool tries 202 inputs and picks two.

```text
Search  202/202 inputs  3711 instructions
Completed 202  faults 0  limited 0  skipped 0
Selected 2  39 instructions
Statements 6/6  branch outcomes 4/4
{"completed":1,"score":76}
{"completed":0,"score":0}
```

The first row takes the award branch. The second skips the score comparison. Across both runs every individual conditional jump has been taken and skipped.

## Check the answers independently

Use the [correct solution](../examples/award.chalk) to supply expected results for those two inputs. Then check the buggy program against the recorded results.

```sh
python3 -m chalkstep profile examples/buggy_award.chalk --cases selected.jsonl --require-complete
python3 -m chalkstep record examples/award.chalk selected.jsonl -o selected.tests.json
python3 -m chalkstep test examples/buggy_award.chalk selected.tests.json --require-complete
```

All three commands succeed. A score of 76 on a finished assignment earns an award in both programs. At zero points on an unfinished assignment, both print zero.

The rule requires an award starting at 75. Try a [behavior comparison](compare.md) over exactly the same range.

```sh
python3 -m chalkstep compare examples/award.chalk examples/buggy_award.chalk --range score=0..100 --range completed=0..1 --save-case threshold.tests.json
python3 -m chalkstep debug examples/buggy_award.chalk --suite threshold.tests.json
```

The comparison exits 1 and records the missing case. In the debugger, use `match`, `why output 1` and `quit`. Only a completed assignment with exactly 75 points exposes the bug within this domain. Coverage counts which decisions were visited. It cannot establish whether each decision used the right threshold.

The same two inputs are included in the [small test suite](../examples/award_small.tests.json). Use [operator mutation](mutation.md) to see two distinct changes they miss.

## How rows are chosen

1. Validate inclusive ranges for every input. At most 4,096 combinations are allowed. A single value like `--range completed=1` fixes an input. Programs with no inputs get one empty input object.
2. Explore the grid in [comparison order](compare.md), starting closest to zero. Collect the visited MARK and SITE instructions plus the zero or nonzero value of each JZ condition. Loop iterations can contribute both outcomes in one run. Even jumps with the same successor on both edges have two outcomes.
3. Exclude faulting or unfinished runs, including their prefixes. Keep the first successful example for each distinct set of visited sites and outcomes.
4. Repeatedly take the example that covers the most new sites and outcomes. Break ties by grid order. Stop at `--max-cases N`, at most 256. Remove any chosen row whose coverage is entirely supplied by the other selected rows. A successful empty program retains one representative.

This greedy rule is deterministic. A smaller covering set may exist. Replaying the selected rows under the same limits and compiler settings reproduces the reported [statement and branch coverage](coverage.md). The rejected rows can be useful for separate error-handling lessons.

## Read a partial result

Try `--max-cases 1`. The result reports both missed zero outcomes as **case limit** because a successful candidate exercised them. Restricting the score to `0..74` leaves the assignment and the nonzero outcome of the if unobserved. **Unobserved** means no successful run tried by this search covered the site. Other inputs, different limits or a faulting execution could reach it.

The default per-run budget is 100,000 instructions and the entire search shares 1,000,000. Use `--limit` and `--total-limit` to adjust these. The report counts attempted, completed, faulting, interrupted and untried inputs. A complete selected set can coexist with interruptions elsewhere.

The search exits 0 when the selected set has full coverage and 3 otherwise. Invalid source returns 1. Invalid flags, invalid ranges and file errors return 2. The optional `-o` path must be new and receives plain JSON Lines if at least one run succeeded, including on partial coverage. An entirely unsuccessful search creates no file. Use `--bytecode` for saved code or `--optimize` for optimized source.

## Python

```python
from chalkstep import compile_source, cover_inputs, record_suite, run_suite

program = compile_source("input x; if x {print 1;} else {print 2;}")
report = cover_inputs(program, {"x": (-3, 3)})
assert report["summary"]["complete"]
assert report["rows"] == [{"x": 0}, {"x": 1}]
suite = record_suite(program, report["rows"])
assert run_suite(program, suite)["summary"]["passed"] == 2
```

The same structure is available through `cover FILE --json`. The search section describes the work of finding the inputs. The summary section counts only the selected set. Missing entries include the PC, source line, column, kind and reason.
