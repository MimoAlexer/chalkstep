# From a wrong answer to the exact instruction

The default workbook includes a clock exercise. Use any of the
[installed](install.md), [portable](portable.md) or source launchers.
The following commands need no working files.

```sh
python3 -m chalkstep learn 1 --list-cases
python3 -m chalkstep learn 1 --try --case "One of each unit" --explain
python3 -m chalkstep walk --lesson 1 --case "One of each unit" --start 9 --count 2
python3 -m chalkstep debug --lesson 1 --case "One of each unit" --start-step 10
```

The check intentionally exits 1. For an input of 3661 seconds, it
finds the first wrong answer at step 10. The walkthrough shows the
two instructions that produce that answer. The debugger pauses with
the zero still on the stack, just before the print.

Type the following commands or redirect the [script](../examples/starter.txt)
into the debugger when running from source.

```text
preview
match
why output 1
back
expect
quit
```

The preview leaves the instruction pending. The match prints 0 and
reports that the case expected 1. The explanation follows the result
back to the literal zero. Undo removes that print from the timeline.
The verdict is pending again, so quitting returns status 3. The
printed line remains in the terminal.

## Keep the case, switch the code

When you have a revised file, supply it after `walk` or `debug`. The
selected case still supplies its inputs. Only the debugger checks the
expected result. The walkthrough narrates the execution even if the
output differs. Use `learn 1 --check my.clock.chalk` to grade all cases.

```sh
python3 -m chalkstep walk examples/gcd_inputs.chalk --lesson gcd --case "pair 1071, 462"
python3 -m chalkstep debug examples/award.chalk --suite examples/award.tests.json --case threshold
python3 -m chalkstep debug --course examples/workshop.course.json --lesson double --case One
```

A custom course supplies its own starter and cases. An exported student
course works without solutions. Select an exact case name when several
are available. A standalone suite requires a program file. Named cases
supply every input and cannot be combined with `--input`.

## Review a prediction

```sh
python3 -m chalkstep practice --focus branch --count 2 --sheet
python3 -m chalkstep walk --example practice --start 30 --count 1
python3 -m chalkstep debug --example practice --start-step 30
```

The second question is a conditional jump. It sees 1 on the stack,
pops it and continues from PC 29 to PC 30. In the debugger, compare
`preview` with `step` to see which command actually advances the
machine. Use `--example walk` for the short arithmetic demo. An example
chooses the entire program. Leave out the filename and case options.
