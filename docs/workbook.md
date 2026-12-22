# Twelve practice programs

For custom exercises and solution-free exports, see the [course file guide](course.md).

Start with `python3 -m chalkstep learn`. The catalog, hints and 130 checks work offline, including in the [portable application](portable.md).

| ID | Exercise | Main idea |
| --- | --- | --- |
| clock | Split seconds into hours, minutes and seconds | Quotient and remainder |
| receipt | Apply a quantity discount after the fifth unit | Branch boundaries |
| countdown | Count down through zero | Loop progress |
| digits | Find the decimal digit sum | An accumulator and a shrinking input |
| gcd | Preserve a shared divisor | Local variables and an invariant |
| average | Average two large integers safely | Checked arithmetic and remainders |
| prime | Test divisibility up to a square root | Short circuits and loop bounds |

Try the [five follow-up challenges](advanced.md) after the first seven lessons.

| ID | Exercise | Main idea |
| --- | --- | --- |
| leap | Check the century rule for leap years | Reusable functions and logical conditions |
| median | Find the middle of three signed integers | Comparisons, ties and safe arithmetic |
| multiples | Count multiples of 3 or 5 without overlap | Loop progress and continue |
| packs | Use the fewest packs for an exact order | A descending search with break |
| table | Add selected products row by row | Nested loops and early exits |

## Try a starter without creating a file

```sh
python3 -m chalkstep learn 1
python3 -m chalkstep learn 1 --try --case "One of each unit"
python3 -m chalkstep learn 1 --hint 1
```

The starter prints 0 for hours. The expected result for 3,661 seconds is 1. This intentional failure returns status 1. Run `learn 1 --try` to grade the starter on every case. Try a passing case with `learn 1 --try --case "Zero time"`. No files are read from your project or created for a built-in trial.

Use an exercise ID or its one-based catalog number with `learn` or the debugger's `--lesson`. The same choices work with a custom course. A number follows the current order. Prefer IDs such as `clock` in reusable scripts. Use `--json` and the same budgets as `--check` for a structured trial report.

## Work through one exercise

```sh
python3 -m chalkstep learn clock
python3 -m chalkstep learn clock --init answer.chalk
python3 -m chalkstep learn clock --check answer.chalk
```

The starter is a valid program that gives some wrong answers. The check reports each case and the first mismatched value. A failed row includes the exact input flags to use with `run` or `debug`. Edit the file, then rerun the check. To explore a specific example, use the debugger with an ordinary named input.

```sh
python3 -m chalkstep debug answer.chalk --input seconds=3661
python3 -m chalkstep learn clock --hint 1
python3 -m chalkstep learn clock --hint 2
```

Alternatively, try `python3 -m chalkstep debug answer.chalk --lesson clock --case "One of each unit"` and use [the match command](case-debug.md) to stop at a wrong value.

A duration of 3661 seconds should produce 1, 1 and 1 on separate lines. Decide which intermediate value represents the seconds remaining after complete hours.

After your attempt, compare your reasoning with `python3 -m chalkstep learn clock --solution`. The command displays an answer and never modifies your file. To see all test inputs and expected outputs use `--cases`. To print just the unmodified starter use `--starter`. The `--init` option creates a new file and refuses to overwrite one.

List case names and inputs without the expected answers using `learn clock --list-cases`. Add `--json` for a structured list. Grade one case with `learn clock --check answer.chalk --case "One of each unit"`. The name must match exactly.

To work on several lessons together, [start a practice folder](progress.md).

## Use the workbook programmatically

```python
from chalkstep import compile_source, lesson, run_suite, workbook

assert len(workbook()) == 12
exercise = lesson("average")
report = run_suite(compile_source(exercise.solution), exercise.suite)
assert report["summary"]["passed"] == 10
```

Use `--check -` to read a proposed solution from stdin, or `--check FILE --json` for a structured report. If the submission fails to compile, the JSON report contains an `error` object with phase, message, name, line, column and source offsets. The exit status is 1. The built-in exercises use the same [lesson runner](lessons-runner.md) as a custom suite. All examples have solutions validated by the VM, the optimized compiler and the independent interpreter. Passing these examples is a starting point for reasoning about the full domain.
