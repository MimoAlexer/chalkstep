# Follow a wrong answer to its source

This example uses [the score program](../examples/buggy_award.chalk). It covers every branch and still gives one wrong answer. Run the check with an explanation.

```sh
python3 -m chalkstep test examples/buggy_award.chalk examples/award.tests.json --case threshold --explain
```

The intentional failure returns status 1. The student printed 0. The expected answer was 1. The report points to the PRINT at step 19, line 8, column 1. That instruction read the unchanged value of `awarded`. Follow the step links in the value history.

```text
    output 1 = 0
      #6  4:15  PUSH 0 = 0
      #7  4:5  STORE 2 = 0  <- #6
      #18  8:7  LOAD 2 = 0  <- #7
      #19  8:1  PRINT = 0  <- #18
```

Why did the assignment in the `if` block never update the value? Look at the last observed decision. Step 16 took the zero branch. Its input came from the strict comparison at step 13. Both operands were 75. Place the [debugger at that step](seek.md) and verify the comparison.

```sh
python3 -m chalkstep debug examples/buggy_award.chalk --suite examples/award.tests.json --case threshold --start-step 13
```

Type `preview`, then `value score >= 75` to test a proposed boundary. The last observed decision is context. It may have no effect on the wrong answer, especially if the program makes other choices between computing and printing a value.

## Check a workbook answer

```sh
python3 -m chalkstep learn 1 --try --case "One of each unit" --explain
python3 -m chalkstep learn clock --check answer.chalk --explain
```

The first command uses the supplied starter. The second checks your own saved answer. The same option works for [custom lessons](course.md).

## Read the evidence in a host

```python
from pathlib import Path
from chalkstep import compile_source, run_suite

program = compile_source(Path("examples/buggy_award.chalk").read_text(encoding="utf-8"))
suite = Path("examples/award.tests.json").read_text(encoding="utf-8")
report = run_suite(program, suite, case="threshold", explain=True)
point = report["cases"][0]["explanation"]
assert (point["step"], point["pc"], point["op"]) == (19, 22, "PRINT")
assert point["values"][0]["value"] == 0
assert point["last_branch"]["decision"]["step"] == 16
```

With `--explain --json`, each failed case includes the same `explanation` field. Passing and skipped rows are unchanged.

| Kind | Point of inspection |
| --- | --- |
| `print` | First wrong or extra printed value |
| `binding` | HALT and the requested final variable, if it exists |
| `halt` | HALT when an output or expected fault is missing |
| `fault` | Attempted instruction and the operands it would consume |
| `input` | Binding failed before any instruction. Only the kind is present |

The suite grades the whole case. A terminal execution error takes priority over an earlier wrong print. The explanation follows that verdict. A fault has `committed=false` and its step is the number of the next attempted instruction. A PRINT uses a one-based output number in the debugger. The expected and actual arrays in the suite use zero-based indices.

Evidence comes from the same run used for grading and coverage. Each case retains a window of 1,024 committed instructions. An incorrect print is captured as it happens, even if the program continues for much longer. An explanation includes up to twelve operations per value and per branch input. See [value history](why.md) for the parent links and explicit truncation flags. A null `last_branch` means there was no conditional jump in the retained window at that point.
