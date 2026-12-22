# Limit the number of printed integers

The [countdown](../examples/countdown.chalk) prints four integers when it starts at four. Try the full run, then let the host accept at most two values.

```sh
python3 -m chalkstep run examples/countdown.chalk --input n=4
python3 -m chalkstep run examples/countdown.chalk --input n=4 --output-limit 2
```

The second command exits with status 1. The diagnostic points at line 3, column 5. The program computed the value 2, but PRINT would add a third result. Successful command output is buffered until HALT, so stdout stays empty. Add `--trace` to see the two accepted PRINT records and the final limit error on stderr. Give `check-trace` the same input and limit to replay that recording.

## Inspect a refusal

When a PRINT would exceed the cap, `vm.preview()` and `vm.step()` raise the same `OutputLimit` diagnostic. Calling `error.render()` directly preserves the actual line, excerpt and original cap. Earlier output and the pending operand are unchanged.

```python
from pathlib import Path
from chalkstep import Machine, OutputLimit, compile_source

text = Path("examples/countdown.chalk").read_text(encoding="utf-8")
vm = Machine(compile_source(text), inputs={"n": 4}, limit=100, output_limit=2, history=40)
try:
    vm.run()
except OutputLimit as error:
    assert error.limit == 2
    assert vm.instruction.op == "PRINT"
    assert vm.output == (4, 3)
    assert vm.stack == (2,)
    assert vm.variables == {"n": 2}
```

`OutputLimit` is a `ChalkError` with phase `limit`. The refusing instruction consumes no work, changes no state and creates no history entry. An expression fault such as division by zero can occur while computing the operand. An exhausted instruction budget wins if execution reaches PRINT without a step left.

An explicit zero lets a host accept programs that only update variables and make assertions. Omit the option or use `output_limit=None` for the default, which still has an instruction budget. Command-line caps and saved session caps must be nonnegative integers with at most 18 decimal digits.

## How the allowance is counted

* The cap counts integers in the current run's output. It has no effect on the number of trace events, prompts or diagnostic bytes. Bound those streams separately when collecting them.
* Undoing PRINT restores its operand and frees a logical output position. Repeating the instruction still consumes work. A debugger may already have shown the original value to a person. Restart clears output and preserves the cap.
* A [saved session](sessions.md) retains the cap. A host can tighten it when restoring. If replay would exceed it, restoration fails.
* Python callers can set `output_limit` on `run`, `interpret`, `Machine`, `Console`, `Batch`, `Profile.run`, `check_trace`, `compare_programs`, `cover_inputs`, `record_suite`, `mutate`, `strengthen` and `run_suite`. The corresponding commands accept `--output-limit`, including `learn --check`.
* A console entry commits as a unit. Batch rows, cases and search candidates each receive a fresh allowance. Failed attempts still consume their committed steps from any shared instruction budget.
* Comparison reports an inconclusive result when the cap interrupts a pair. Coverage search discards unfinished candidates. Recording aborts the whole suite on a limit. Lesson tests may explicitly expect a limit error, including its exact message and source position.
