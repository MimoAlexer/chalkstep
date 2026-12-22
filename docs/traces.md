# Check a stack trace

Predict the stack after each operation in [stack.chalk](../examples/stack.chalk).

```text
print 7 - 2 * 3;
```

The value 7 stays at the bottom while 2 and 3 are multiplied. A student wrote 5 as the product in [a short trace](../examples/stack_mistake.jsonl). Ask the checker to find the first mismatch.

```sh
python3 -m chalkstep check-trace examples/stack.chalk examples/stack_mistake.jsonl
```

```text
trace record 5  pc=4  1:13  after[1]  expected 6, got 5
```

Record numbers start at one. Stack indices start at zero at the bottom. The multiplication is at column 13 of line 1. The stack should be [7, 6]. Change `"after":[7,5]` to `"after":[7,6]` in a copy of the file. Run the same check on the copy with `--prefix`. All five records now match. Without that flag the checker asks for the rest of the program.

To compare two programs directly, use [trace-diff](trace-diff.md). It compares the actual transitions in order and shows the first differing stack or side effect.

## Verify a recording

In a fresh working directory with these examples, choose a new filename for the recording. The shell's redirection operator can replace an existing file.

```sh
python3 -m chalkstep run examples/gcd.chalk --trace 2> gcd.jsonl
python3 -m chalkstep check-trace examples/gcd.chalk gcd.jsonl
```

```text
matched  halt  records=74  steps=74  prints=1  peak stack=2
```

The run prints 21 on stdout. The checker reruns the program and compares records in order. The program determines each instruction. A recorded jump, stack or write can never steer the machine. The checker stops reading at the first discrepancy and reports only the matching prefix in the summary counts.

- Use the same source, input flags, optimization setting and instruction limit as the recording. For a trace captured with `exec`, pass the saved file and `--bytecode` to the checker.
- Use `-` in place of **either** filename to read stdin. Pipe the recording as UTF-8 JSON Lines.
- A complete trace ends with HALT or a matching runtime or budget fault. The final fault record includes the exact program name, phase, message, line, column and half-open offsets. Keep the same input path when checking fault records. A fault adds a record without committing a step. The print count includes earlier PRINTs, even when the failed program withheld stdout.
- The checker requires a program that compiles, verifies and accepts its input bindings. Pre-execution failures such as invalid source, missing inputs or file errors cannot be replayed as execution traces.
- `--prefix` accepts a nonempty matching prefix ending on a record boundary. An invalid last record, extra data after termination, a blank row or an empty file is always rejected. The last record may omit its newline.
- Each record is limited to 32 KiB including its line ending. Duplicate fields, malformed UTF-8, floats, nonfinite numbers, changed or missing fields and booleans substituted for integers fail. Whitespace and key order can vary. Preserve exact signed 64-bit values when editing JSON.
- A match returns status 0, including a faithfully recorded fault. A mismatch or invalid program returns 1. I/O or command errors return 2. A match confirms agreement with this execution. It cannot establish where a recording came from or distinguish different programs with identical traces.

## Embed a check

```python
import json
from io import StringIO
from chalkstep import Machine, check_trace, compile_source, trace_record

program = compile_source("print 7 - 2 * 3;")
recording = StringIO()
for event in Machine(program).trace():
    print(json.dumps(trace_record(event)), file=recording)
recording.seek(0)
check = check_trace(program, recording)
assert check.ok and check.termination == "halt"
assert (check.records, check.prints, check.max_stack) == (8, 1, 3)
```

The Python function accepts text, bytes or a readable binary or text stream. Its keyword arguments are `inputs`, `limit` and `allow_prefix`. It consumes one bounded record at a time and retains the ordinary machine state including printed values. A TraceCheck exposes `ok`, `termination`, `records`, `steps`, `prints`, `max_stack` and `issue`. The issue, when present, identifies the mismatched record, PC, line, column, field and message. Use `check.report()` or the CLI's `--json` for the equivalent structured data.
