# Predict a short execution

Run this command with no arguments. You need no files beyond the installed command, the portable application or the source package.

```sh
python3 -m chalkstep practice
```

The [built-in example](../examples/practice.chalk) divides 7 by 3 and checks that the quotient and remainder reconstruct the original value. The first two prompts ask about DIV and MOD. Run `python3 -m chalkstep walk --example practice --start 10 --count 1` to [inspect the first answer](starter.md).

```text
1. #10  pc=9  DIV  @3:11  stack=[7, 3]  New top of stack? (or fault)
2. #15  pc=14  MOD  @4:11  stack=[7, 3]  New top of stack? (or fault)
```

Enter `2` and `1`. The command shows what happened to the stack after each answer. The later questions ask about an assertion, a conditional jump and a negation. Use the number after `pc=` to identify the current instruction. The number after `#` counts the instruction in the actual execution, so a loop may visit one PC repeatedly.

* For a calculation or comparison, enter the resulting integer. A true comparison gives 1 and a false one gives 0.
* For JZ enter the next **PC**. A zero on top takes the indicated target. Any other value advances to the next address.
* For ASSERT use `ok` when it succeeds. Use `fault` for an instruction that would fail, such as division by zero.
* Use `skip` to reveal the effect and count a missed answer. Use `quit` to stop an interactive session.

## Print a sheet or grade a saved attempt

```sh
python3 -m chalkstep practice --sheet
python3 -m chalkstep practice --answers examples/practice.txt
python3 -m chalkstep practice --focus branch --sheet --json
```

A worksheet includes the question number, instruction, location and incoming stack. The sheet omits answer fields. Later stacks can reveal earlier results, so this is a self-study tool. The bundled [reply file](../examples/practice.txt) scores 10/10 for the default program.

Use one answer per line with a maximum of 64 characters. The file grader rejects malformed answers and extra lines. In interactive mode an invalid token prompts a retry. An interrupted attempt reports how many questions remain. `--json` requires either `--sheet` or `--answers`.

## Bring your own program

```sh
python3 -m chalkstep practice examples/gcd.chalk --focus branch --count 4
python3 -m chalkstep practice examples/sum.csa --asm --input n=5 --focus stack --sheet
python3 -m chalkstep practice examples/stack.chalk --sheet
```

A saved program accepts `--bytecode`. Language source accepts `--optimize`. The generated exercises reflect that exact program, so constant folding may eliminate all the arithmetic in the last example. You can pass `-` for a program or answer stream. Reserve stdin for just one purpose.

`--focus mixed` selects binary arithmetic, comparisons, boolean normalization, unary operations, JZ and ASSERT. `stack` selects only the calculations and `branch` selects JZ and ASSERT. There are up to 10 questions by default. Set `--count N` from 1 through 64. The builder follows a single run, ending when it reaches the requested count, HALT or a selected runtime fault. It never continues past a fault or sends the program's PRINT values to the terminal.

A fault outside the selected focus, a depleted `--limit` or an exceeded `--output-limit` interrupts generation and emits a diagnostic. The executable checks instructions up to and including the last question. It cannot certify what happens beyond that point.

The command returns 0 for a nonempty worksheet or perfect attempt, 1 for a completed attempt with mistakes or a language error, 2 for usage and file problems and 3 for no questions or an incomplete attempt.

## Use the generator in a host

```python
from chalkstep import compile_source, practice

program = compile_source("input n; print 12 / n;")
session = practice(program, inputs={"n": 3})
assert session.sheet()["count"] == 1
assert session.grade(["4"])["status"] == "pass"
fault = practice(program, inputs={"n": 0})
assert fault.grade(["fault"])["status"] == "pass"
```

`Practice.questions` holds immutable [one-step questions](predict.md). For a learner-facing view, send only `.sheet()`. Call `.grade(replies)` with an iterable of answer strings to produce per-question feedback and a summary. The same deck can be graded again without replaying the program.
