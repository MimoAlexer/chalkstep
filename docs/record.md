# Turn observations into regression tests

A saved case records what the selected program did. Before relying on it, check that behavior against the assignment. Recording an incorrect solution preserves its mistakes.

## Keep the threshold case

The award rule says that a completed assignment earns an award at 75 points or more. Put the version that implements the specification on the left. Use a new output path.

```sh
python3 -m chalkstep compare examples/award.chalk examples/buggy_award.chalk --range score=0..100 --range completed=0..1 --save-case threshold.tests.json
python3 -m chalkstep test examples/award.chalk threshold.tests.json
python3 -m chalkstep test examples/buggy_award.chalk threshold.tests.json
```

The first command exits 1 because it found a difference. The second passes. The third fails with `output[0]  expected 1, got 0`. Open the saved file and check the inputs.

```json
{"format":"chalkstep-tests/1","cases":[
  {"inputs":{"completed":1,"score":75},"name":"counterexample","output":[1]}
]}
```

Try `python3 -m chalkstep debug examples/buggy_award.chalk --suite threshold.tests.json` and type `match` to [stop at the first wrong print](case-debug.md).

An agreement or an inconclusive search leaves the destination untouched. A differing pair reuses the completed left run. Add `--json` to see the path in the comparison report's `saved_case` field.

## Record several cases

The [division inputs](../examples/divisions.jsonl) cover a negative quotient, division by zero and signed overflow.

```sh
python3 -m chalkstep record examples/divide.chalk examples/divisions.jsonl -o division.tests.json
python3 -m chalkstep test examples/divide.chalk division.tests.json
```

The test command reports three passing cases. The first expects `[-2]`. The next two check the runtime phase and the exact message. You can reformat the source without needing to update locations. Add explicit `line` and `column` fields by hand if a fault location is part of the assignment.

Each line supplies one complete JSON input object. Use `{}` for a program without inputs. Every run starts with fresh state. Case names count up from `case 1`. Omit `-o` to write the suite to stdout. Either file can be `-` for stdin. Use `--optimize` with source, or `--bytecode` with a saved program.

By default a successful run records all printed values. Add `--globals` to record the entire set of final global names and values, including updated inputs. This uses `chalkstep-tests/2`, which adds an exact `globals` field. An empty object expects no globals. To check only some names, replace it with a `bindings` object containing the required names. The two fields are mutually exclusive.

```sh
python3 -m chalkstep record examples/gcd_inputs.chalk examples/pairs.jsonl --globals -o gcd.tests.json
python3 -m chalkstep test examples/gcd_inputs.chalk gcd.tests.json --case "case 1"
```

For the first pair, Euclid's algorithm should print 21 and leave `a=21` and `b=0`.

## Limits

The [lesson format](lessons-runner.md) allows 1 to 256 cases, 4,096 expected values per case and a total of 1 MiB. Input rows are limited to 64 KiB each, including the line ending. Malformed rows, invalid inputs, instruction limits and oversized results abort recording before any suite is emitted. Both commands create new files exclusively. Use `--limit` and `--total-limit` for the [per-run and shared budgets](inputs.md).

## Python

```python
from chalkstep import compare_programs, compile_source, record_suite, run_suite

a = compile_source("input x; print x >= 2;")
b = compile_source("input x; print x > 2;")
examples = record_suite(a, [{"x": 1}, {"x": 2}, {"x": 3}])
assert run_suite(b, examples)["summary"]["failed"] == 1

report = compare_programs(a, b, {"x": (-3, 3)}, capture=True)
assert report["status"] == "different"
assert run_suite(a, report["suite"])["summary"]["passed"] == 1
assert run_suite(b, report["suite"])["summary"]["failed"] == 1
```

Both functions accept `include_globals=True`. The comparison only supplies `suite` when a difference was found and capture was requested.
