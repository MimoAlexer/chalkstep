# Inspect a failed entry

Run the [worked session](../examples/postmortem.repl) with the regular console.

```sh
python3 -m chalkstep repl < examples/postmortem.repl
```

It commits `n = 7` and `d = 0`. Then it tries two statements together.

```text
print 100; n = n / d;
```

Division by zero rejects the entire entry. The first print never reaches
stdout. At `:last`, the console repeats the source diagnostic and shows
the attempted instruction, `DIV  stack=[7, 0]`, and one discarded print.
The final query prints 7. The command returns status 1 because the session
included an error.

## Reading the evidence

* The rightmost stack value is the top. The failed division leaves both
  operands available. For an assertion the top value is the rejected test.
* The step is one-based and the instruction address starts at zero. They
  belong to this entry's compiled program, which loads earlier values as
  inputs. A combined `:disasm` listing has different addresses.
* A saved function failure reports the location in its definition and
  the names of active calls, outermost first. Syntax and resolution
  failures have no attempted instruction.
* Only the most recent failed submission is kept. Inspecting it consumes
  no budget. Subsequent successes and undo leave it available. Another
  rejected submission replaces it and `:reset` clears it. Errors in
  console commands such as `:save` are separate from guest submissions.

## Python hosts

```python
from chalkstep import ChalkError, Console

shell = Console()
shell.submit("let n = 7")
try:
    shell.submit("n / 0")
except ChalkError:
    error = shell.last_failure
    assert error.op == "DIV" and error.stack == (7, 0)
    assert shell.variables == {"n": 7}
    print(error.render())
```

The frozen `ConsoleFailure` stores the submitted text, phase, message,
span, call names and a small instruction snapshot. The stack is a tuple.
`discarded_outputs` counts any staged prints. No live VM, exception
traceback or output buffer is retained by the snapshot. For a source
size error the stored text is capped at 65,536 characters.
