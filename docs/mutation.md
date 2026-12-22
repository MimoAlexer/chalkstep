# Which mistakes can the tests catch?

A finished assignment earns an award with at least 75 points. The [small suite](../examples/award_small.tests.json) exercises every statement and every branch outcome in the [solution](../examples/award.chalk). Run it, then try two single-operator changes.

```sh
python3 -m chalkstep test examples/award.chalk examples/award_small.tests.json --require-complete
python3 -m chalkstep mutate examples/award.chalk examples/award_small.tests.json
```

```text
Baseline  passed  2 cases
5:14  && -> ||  survived
5:23  >= -> >  survived
Detected 0  survived 2  inconclusive 0  untested 0  steps 117
```

One row has both conditions true. The other has both false. On these rows AND and OR always agree. Neither row tests exactly 75 points. Before reading further, write two cases that could expose those changes.

## Compare the larger suite

```sh
python3 -m chalkstep mutate examples/award.chalk examples/award.tests.json --strict
```

```text
Baseline  passed  5 cases
5:14  && -> ||  detected  unfinished  output[0]  expected 0, got 1
5:23  >= -> >  detected  threshold  output[0]  expected 1, got 0
Detected 2  survived 0  inconclusive 0  untested 0  steps 160
```

The [larger suite](../examples/award.tests.json) has an unfinished high-scoring submission and a completed submission at exactly 75. The first reveals a missing requirement. The second reveals an off-by-one error. The debugger can [run just one case](case-debug.md) against the [buggy solution](../examples/buggy_award.chalk).

Try [finding both missing cases automatically](strengthen.md) over a finite range of scores and completion flags.

## What changes

Each trial substitutes one binary operator in the resolved program. The table is fixed. A test cannot inject a transformation or execute host code.

| Original | Replacement |
| --- | --- |
| `+`, `-` | `-`, `+` respectively |
| `*`, `/`, `%` | `/`, `*`, `/` respectively |
| `<`, `<=` | `<=`, `<` respectively |
| `>`, `>=` | `>=`, `>` respectively |
| `==`, `!=` | `!=`, `==` respectively |
| `&&`, `\|\|` | `\|\|`, `&&` respectively |

Operators are visited from left to right by source position. Unary signs, declarations, comments and assignments are excluded. A function operator changes in every inlined copy for that trial. An unused definition still contributes one site per binary operator. Each compiled variant goes through the same bytecode verifier. No source file is modified.

Grouping remains fixed. For `x && y && z`, the first trial evaluates `(x || y) && z`. Replacing text and reparsing would instead evaluate `x || (y && z)`. Source positions also remain fixed, so changing a one-character comparison cannot shift a later expected fault column.

## Read a report

* The unchanged program must pass the full [suite](lessons-runner.md) before any changes run. Fix a failed baseline first. Suites expecting resource limits are unsuitable for this comparison and are rejected.
* **Detected** means a completed case disagreed on an asserted output, binding, global set or error expectation. The first definite difference and case name are recorded.
* **Survived** means every case passed. An unused expression, an unasserted variable or an equivalent operation can all survive. A surviving change suggests a question to investigate. It does not prove a test is missing.
* **Inconclusive** means at least one case hit a budget and no case showed a definite difference. A later completed failure supplies valid evidence even after an earlier timeout. The JSON report retains the number of interrupted runs and the first interruption.
* **Untested** counts operators skipped when a baseline, aggregate budget or operator cap prevented a trial. The command tries up to 64 operators. Set `--max-mutants N` between 1 and 128 to change the cap.

`--limit` allows 100,000 committed instructions per run by default. `--total-limit` shares 1,000,000 across the baseline and all variants. `--output-limit` optionally caps each run's result length. These budgets apply to execution. The operator cap also bounds compilation work.

Exit 0 means a complete analysis, including a program with no binary operators. `--strict` returns 3 when any change survives. An incomplete analysis also returns 3. A failing baseline or invalid suite returns 1. Usage and file errors return 2.

## Python

```python
from pathlib import Path
from chalkstep import mutate

example = Path("examples")
report = mutate(
    (example / "award.chalk").read_text(encoding="utf-8"),
    (example / "award.tests.json").read_text(encoding="utf-8"),
    max_mutants=12, total_limit=5_000,
)
assert report["status"] == "complete"
assert [row["case"] for row in report["mutants"]] == ["unfinished", "threshold"]
```

Each row includes the original half-open character offsets, line, column, operator, replacement and work charged. The library and `--json` use the same fields.
