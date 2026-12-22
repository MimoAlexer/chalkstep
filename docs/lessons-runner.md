# Check a learner's program against named cases

Two versions of a program can visit all the same branches and still compute different results. The [award lesson](../examples/award.tests.json) catches exactly that situation.

```sh
python3 -m chalkstep test examples/award.chalk examples/award.tests.json --require-complete
python3 -m chalkstep test examples/buggy_award.chalk examples/award.tests.json
```

The first command passes all five cases. The second intentionally exits 1. Both cover six of six statements and four of four branch outcomes. At 75 points the second program prints zero because it compares with `>` where `>=` is required.

```text
FAIL    threshold  (20 steps)
  Reproduce with --input score=75 --input completed=1
  output[0]  expected 1, got 0
```

Use [`--explain`](feedback.md) to see the offending PRINT, its input values and the last observed decision. Try isolating the case and watching the variables at the decision.

```sh
python3 -m chalkstep test examples/buggy_award.chalk examples/award.tests.json --case threshold
python3 -m chalkstep debug examples/buggy_award.chalk --input score=75 --input completed=1 --break 5
```

Type `continue`, `value score > 75` and `value score >= 75`. Compare the two expressions before editing a copy of the program.

To load the inputs and expectations together, try `debug examples/buggy_award.chalk --suite examples/award.tests.json --case threshold`. Type `match` to [catch the first incorrect print](case-debug.md).

## Write a suite

A suite is a UTF-8 JSON document. It contains no callbacks, shell commands, regular expressions or code snippets. It applies to one program supplied separately.

```json
{
  "format": "chalkstep-tests/1",
  "cases": [
    {"name": "signed quotient",
     "inputs": {"numerator": -7, "denominator": 3},
     "output": [-2], "bindings": {"denominator": 3}},
    {"name": "division by zero",
     "inputs": {"numerator": 7, "denominator": 0},
     "error": {"phase": "runtime", "line": 3, "column": 17}}
  ]
}
```

Try `python3 -m chalkstep test examples/divide.chalk examples/divide.tests.json` for the full division lesson.

- Give each case a unique printable name. The optional inputs object maps variable names to signed 64-bit integers. The default is an empty object.
- Provide exactly one of output or error. Output is the entire sequence in order, including duplicates. An empty list expects silence. Add bindings to check selected final values without checking all other globals.
- Error expectations require a phase of input, runtime or limit. Optional message, line and column fields must match exactly. Use one-based source positions. An expected failure does not compare final bindings.
- The suite is validated before execution. Each case starts in a fresh VM state. The first mismatch for every case is reported, including the zero-based output index or the differing binding or error field.

The file limit is 1 MiB. A suite has 1 to 256 cases and up to 4,096 expected outputs per case. Per-case and aggregate budgets follow [batch execution](inputs.md). Exhausting the shared allowance cannot satisfy a case expecting its own limit error. Any remaining cases are marked skipped.

For exact final names and values, `chalkstep-tests/2` also accepts a `globals` object in place of `bindings`. Even one extra name fails an exact comparison. See [recording examples](record.md) to generate a suite from JSON Lines or a comparison.

## Automation and embedding

Pass `--json` for a report with summary, cases and aggregate coverage. A failed or skipped case exits 1. A passing run with `--require-complete` exits 3 if any statement or conditional outcome was missed. Usage or I/O failures exit 2. A successful run exits 0. Use `--bytecode` on saved programs, `--optimize` for optimized source, or `-` for exactly one of the two input files.

```python
from pathlib import Path
from chalkstep import compile_source, run_suite

program = compile_source(Path("examples/award.chalk").read_text(encoding="utf-8"))
tests = Path("examples/award.tests.json").read_text(encoding="utf-8")
report = run_suite(program, tests, case="threshold")
assert report["summary"]["passed"] == 1
```

The test runner verifies functional behavior for the supplied inputs. As with all example-based testing, a passing suite does not establish correctness on other inputs.
