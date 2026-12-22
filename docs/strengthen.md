# Find test cases the suite is missing

Start with a program you trust. The [award solution](../examples/award.chalk) requires a completed assignment and at least 75 points. Two cases [cover every branch but miss two operator changes](mutation.md). Search for examples that distinguish the solution from those changes.

```sh
python3 -m chalkstep strengthen examples/award.chalk examples/award_small.tests.json --range score=0..100 --range completed=0..1 -o expanded.tests.json
python3 -m chalkstep test examples/award.chalk expanded.tests.json --require-complete
python3 -m chalkstep mutate examples/award.chalk expanded.tests.json --strict
```

The new file keeps the two original cases and adds two more.

| Change | Completed | Score | Correct output | Changed output | Pairs checked |
| --- | ---: | ---: | ---: | ---: | ---: |
| AND becomes OR | 1 | 0 | 0 | 1 | 3 |
| At least becomes greater than | 1 | 75 | 1 | 0 | 153 |

The program passes all four cases. Each changed program now fails at least one case. Try debugging just the new cutoff test in the intentionally incorrect solution.

```sh
python3 -m chalkstep debug examples/buggy_award.chalk --suite expanded.tests.json --case "operator 5:23"
```

Type `match`, then `why output 1`. You should see 0 where the new case expected 1. For a correct reference implementation, repeat with `examples/award.chalk`.

## How the search works

1. The [mutation survey](mutation.md) verifies the original suite, then classifies each single-operator change. A failed baseline or an incomplete survey stops generation.
2. For each survivor in source order, [compare](compare.md) checks the unchanged and changed programs on the requested grid. The first differing pair supplies a witness. A completed search without a difference establishes agreement on those inputs only.
3. The search keeps one suggestion per distinct input, even if it exposes several changes. Its name comes from the first operator's line and column. A numeric suffix resolves name collisions. This deterministic selection does not guarantee the fewest possible tests.
4. With `-o NEW`, a complete search appends cases to a copy of the original suite. Existing files are protected. A search with no suggestions or an interruption writes nothing. A case, output or size limit violation rejects the entire export.

Each input needs one inclusive range, with at most 4,096 combinations. A fixed value such as `--range completed=1` also works. Programs without inputs have one empty input row. Candidates are ordered by the sum of absolute input values. Ties compare the alphabetically sorted inputs by magnitude, preferring positive to negative.

Expected answers come from the unchanged program. Check them against the exercise specification before using them as a grading key. Both the inputs and expected values appear in the saved suite. With `--globals`, new successful cases also assert the complete final bindings. This can strengthen a prior case that checked only printed values, even with the same input. Existing cases retain their original assertions. A captured runtime fault checks its phase and message.

## Limits and partial results

The baseline, variants and both sides of every comparison share `--total-limit`. The award example spends 117 instructions on its survey and 110 and 5,507 on the two searches. Try `--total-limit 5733` to interrupt the second search just before it finishes. `--limit` and `--output-limit` apply to each run. The first interrupted pair makes that operator's search inconclusive. The report keeps any evidence collected so far.

Exit 0 means the analysis finished. `--strict` returns 3 if any survivor agrees with the original throughout the grid. An incomplete analysis returns 3 even without `--strict`. Baseline failures, invalid suites and invalid source return 1. Usage and I/O errors return 2.

## Python

```python
from pathlib import Path
from chalkstep import mutate, strengthen

folder = Path("examples")
code = (folder / "award.chalk").read_text(encoding="utf-8")
tests = (folder / "award_small.tests.json").read_text(encoding="utf-8")
result = strengthen(code, tests, {"completed": (0, 1), "score": (0, 100)}, capture=True)
assert result["summary"]["steps"] == 5734
assert result["summary"]["suggested"] == 2
assert mutate(code, result["suite"])["summary"]["survived"] == 0
```

The `survey` field contains the entire original mutation report. Each entry in `searches` identifies a survivor and its comparison outcome. `suggestions` groups source sites by input. With `capture=True`, the returned `suite` field contains the expanded JSON when export is possible. The library never writes a file.
