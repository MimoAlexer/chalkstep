# Three debugger exercises

Use these from the extracted project directory. Each exercise starts with a prediction and ends with a way to check it.

## 1. Follow a remainder across the stack

Run `python3 -m chalkstep debug examples/gcd.chalk --break 5`. Type `continue`. The first pair of values is 1071 and 462. How many instructions put the first remainder into a variable?

Type `step` five times. The first instruction is MARK. The next two LOADs produce the stack `[1071, 462]`. MOD produces `[147]` and STORE empties the stack, assigning 147 to `remainder`. Type `continue` to reach the next iteration. The old local has been cleared. Type `delete 5` and `continue` to see 21.

## 2. Can a division by zero stay in a valid program?

```sh
printf 'print 0 && 1 / 0;\n' | python3 -m chalkstep disasm -
printf 'print 0 && 1 / 0;\n' | python3 -m chalkstep run - --trace
```

Find DIV in the listing. The trace skips it. JZ pops the zero and branches to the fallback PUSH. The verifier proves both paths leave one value for PRINT, although only one path is taken at runtime.

Change the first zero to one. The trace now ends in a JSON error pointing to the slash. The failed instruction leaves the operand stack untouched. Try `python3 -m chalkstep debug examples/fault.chalk` followed by `continue`, `state` and `restart` to inspect a fault and rewind.

## 3. Break a bytecode program on purpose

In a Python prompt opened in the project directory, build a program with a missing operand.

```python
from chalkstep import ChalkError, Instruction, Program, Span, verify

s = Span(0, 0)
bad = Program("", (Instruction("NEG", None, s), Instruction("HALT", None, s)), ())
try:
    verify(bad)
except ChalkError as error:
    print(error.message)
```

The verifier reports `pc 0: stack underflow at NEG`. First add PUSH before NEG. The error moves to HALT because the stack is no longer empty. Then insert PRINT before HALT. Verification now succeeds. Inspect `verify(fixed).heights` and predict the maximum stack size.
