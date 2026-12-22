# Step into a formula

The [distance example](../examples/functions.chalk) defines two pure functions.

```text
fn square(x) = x * x;
fn distance2(ax, ay, bx, by) = square(bx - ax) + square(by - ay);
```

Distance squared needs two products and a sum. With the points (0, 0) and (3, 4), the products are 9 and 16. The program prints 25.

```sh
python3 -m chalkstep run examples/functions.chalk --input x=3 --input y=4
python3 -m chalkstep run examples/functions.chalk --input x=3 --input y=4 --reference
python3 -m chalkstep debug examples/functions.chalk --input x=3 --input y=4 < examples/functions.txt
```

The [debugger script](../examples/functions.txt) stops twice on the definition of square. These are the stops with the default compiler.

| PC | Parameter x | Stack | Expression to calculate |
| ---: | ---: | --- | --- |
| 18 | 3 | [] | 3 × 3 |
| 27 | 4 | [9] | 4 × 4 |

At PC 27, type `why stack 0`. The earlier product is waiting for its partner. Now type `why x` to see the subtraction that produced 4. The parameter hides the original input x, which remains 3 in slot 0. You can inspect it with `why slot 0`.

To pause on the returning value and see each call site, try [the frame navigation exercise](frames.md).

## What a function can see

A definition begins with `fn`, has zero or more comma-separated parameters and ends with a single expression and a semicolon. Definitions belong at the beginning of the program, alongside input declarations. Each parameter name must be unique in its own definition. A call supplies exactly one value for every parameter.

A function can refer only to its parameters and earlier functions. Pass a global variable as an argument to use its value. Function names and variable names are separate. In `fn twice(twice) = twice + twice;`, the two reads are the parameter. A call such as `twice(3)` identifies the function.

Functions cannot assign variables, print, call themselves, call a later definition or invoke any host operation. All names are checked before execution, including references inside an unused function. The reference interpreter evaluates bodies with separate parameter dictionaries.

## Predict a fault

```text
fn first(a, b) = a;
print first(7, 1 / 0);
```

Both arguments run once in source order before the call begins. The division fails even though the function ignores b. The optimizer keeps that behavior. Now change the last line to `print 1 || first(7, 1 / 0);`. The OR already knows its answer. The entire call is skipped and the program prints 1.

## Inspect the translation

```sh
python3 -m chalkstep disasm examples/functions.chalk
```

Each call is expanded into ordinary verified stack code.

1. Evaluate the arguments from left to right. Earlier operands remain below them.
2. STORE the arguments into parameter slots in reverse order, popping the last argument first.
3. Stop at a SITE instruction mapped to the header of the definition. SITE preserves the current stack. MARK still requires an empty stack at ordinary statements.
4. Evaluate the expression, leaving one result on top.
5. CLEAR the parameters. The caller continues with the result on its stack.

Each parameter has a dedicated slot. In `square(square(2))` the inner call has already released its slots when the outer one binds 4. In calls inside a body, each callee is earlier in declaration order than the calling function. Cyclic dependencies are impossible and no two active calls can need the same slot. The compiler allocates parameters in reverse definition order so an active callee's parameters appear above any same-named caller variables.

The debugger displays all initialized slots as live bindings, with the highest matching slot visible for each name. A watch can pause during argument binding or cleanup. At a SITE all parameters have been bound. The source language's parameter-only rule still applies inside the function body. Conditional breakpoints can inspect visible values with ordinary arithmetic. Debugger expressions exclude calls.

## Stay within the limits

The compiler measures each definition once, before optimization. It uses the measurement of each earlier function to calculate the expanded expression depth, maximum stack demand and instruction count of a new call. This catches a chain of functions that would repeatedly duplicate one another before emitting their expanded bodies. Each pending earlier argument contributes one stack entry while the next argument runs.

The limits are 96 levels of expanded expression nesting, 256 stack entries, 256 variable and parameter slots, and 65,536 instructions for the whole program. The instruction budget also applies during execution. These limits keep a teaching program small enough to inspect. See [bytecode](bytecode.md) for the SITE file format.

For a prompt-based exercise, run `python3 -m chalkstep repl < examples/functions.repl`. The [console script](../examples/functions.repl) defines two formulas, prints 25 and 16 and lists the exportable source.
