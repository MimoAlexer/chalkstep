# Stop when a condition becomes true

Suppose you want to see the first iteration of Euclid's algorithm whose divisor is less than 200. Run the following command in a shell that supports single quotes.

```sh
python3 -m chalkstep debug examples/gcd.chalk --when '5=b < 200'
```

Type `continue`. The first iteration has b equal to 462, so execution continues until b is 147. Try these commands.

```text
value a % b
value b != 0 && a / b >= 3
state
delete 5
continue
quit
```

The debugger reports 21 and 1 on its diagnostic stream. The program has still not executed its remainder assignment. After continuing, the program prints 21 on stdout. The [scripted version](../examples/conditions.txt) installs the conditional breakpoint with `when 5 b < 200`.

## Conditions and scope

Use `when LINE EXPR` to set or replace a condition. `break LINE` restores an unconditional breakpoint at that line. `delete LINE` removes both. Multiple statements on a single line share that line's condition, evaluated separately at each MARK or SITE. The debugger expression evaluator accepts arithmetic on the visible names and excludes function calls. To inspect a function, break on its header and inspect the parameter values. Step commands act directly, while continue and tick respect conditional stops.

A probe sees the variables currently in scope, including shadowing. Every name it mentions must be bound at this stop, including names in a short-circuited expression. This precondition avoids silently substituting a value for a missing variable. Short circuiting still protects against arithmetic errors in unevaluated operands.

If a condition cannot be evaluated, the VM reports `condition-error` before the marked instruction. The program is unchanged. Inspect the diagnostic, replace or delete the condition, or continue to skip the current stop once. A failed edit leaves the earlier condition intact.

## Python host

```python
from chalkstep import Machine, compile_source

vm = Machine(compile_source("let x = 4;\nwhile x { x = x - 1; }"))
vm.add_breakpoint(2, condition="x == 2")
assert vm.resume() == "breakpoint"
assert vm.inspect("x * 3") == 6
assert vm.variables == {"x": 2}
vm.remove_breakpoint(2)
assert vm.resume() == "halt"
```

`vm.conditions` is a detached dictionary mapping line numbers to expressions. `vm.last_condition_error` holds the latest probe diagnostic after a condition-error stop. Saved sessions retain the expressions and current pause boundary. Restoring a session does not replay diagnostic text.

## Expression limits

The parser requires exactly one Chalkstep expression. Assignments, blocks, calls and trailing statements are rejected. A separate VM receives a snapshot of the referenced integers and computes one result. Its stack, output, history and step count are private to the probe. Inspecting a value neither advances the program nor consumes its budget.

The debugger supports 32 conditional breakpoints, 512 characters and 64 distinct names per expression, and a hard cap of 2,048 virtual instructions per evaluation. Probe work is additional host work. The machine's normal arithmetic, overflow and syntax rules still apply.
