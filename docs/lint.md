# Catch a stalled loop before running it

```sh
python3 -m chalkstep lint examples/stalled.chalk
python3 -m chalkstep lint examples/count.chalk --strict
python3 -m chalkstep run examples/count.chalk --input limit=4
```

The [first program](../examples/stalled.chalk) declares n on line 3 and compares it to limit on line 5. Inside the loop, line 6 declares a second n.

```text
while n < limit {
    let n = n + 1;
    total = total + n;
}
```

The initializer reads the outer zero and stores one in a new local slot. The block clears this slot before the guard runs again. With a positive limit the guard always sees zero. The linter identifies both the unchanging loop guard and the shadowed name. Remove `let` from line 6 to assign to the original counter. The [corrected program](../examples/count.chalk) prints 10 for limit = 4.

## Read the warnings

| Code | Meaning |
| --- | --- |
| `shadowed-name` | A local hides a visible name. The message identifies the outer declaration. |
| `unused-function` | No call to this function remains after local expression simplification. |
| `unused-parameter` | The simplified body does not use this parameter. Its argument still runs. |
| `unused-value` | Every structural path loses this particular value before a read or successful return to the host. |
| `constant-guard` | A locally simplified condition fixes the result of an if or prevents a while body from running. |
| `invariant-loop` | The guard cannot change on another iteration and there is no break targeting the loop. If entered, the loop cannot exit normally. It could still fault. |
| `zero-divisor` | A division or remainder has a constant zero divisor if evaluated. |
| `false-assertion` | The assertion always fails when reached. |

Shadowing can be intentional. A deliberate `assert 0;` can mark a path that must never run. Read each warning in context. Warnings have no effect on compilation or execution.

## How the analysis works

For each instruction, consider the set of slots whose values can still be read. Begin at HALT with every top-level binding, since the embedding application can inspect them. Moving backward, a LOAD adds its slot. A STORE, INPUT or CLEAR removes the previous value of its slot. At a branch take the union of both successors' sets. A worklist repeats the calculation around loops until no bits change.

A STORE or INPUT whose slot is absent from the set immediately **after** the instruction wrote an unused value. An old value overwritten on only one branch may still have a use on the other. The analysis includes structural paths, even if a condition happens to be constant. Tests compare its results with a separate forward search from each write.

Other warnings use source scopes, loop ownership and [local constant folding](optimization.md). A break in an inner loop cannot exit an outer loop. A write to a shadowing local cannot change a guard that reads the outer variable. The loop rule allows a possible assignment anywhere in the body, including an assignment that writes the same value. This conservative check cannot prove termination. Arithmetic warnings only use local simplification and never rely on values guessed for input variables.

## Integrate with a lesson

```sh
python3 -m chalkstep lint examples/stalled.chalk --json --strict
```

Valid programs return status 0 unless `--strict` is set and there are warnings, in which case the status is 3. An invalid program returns 1. JSON contains a count and a diagnostics array in source order. Each item has a code, message, hint, line, column and half-open source span. A compilation error produces an error object instead.

```python
from chalkstep import lint

source = "let x=0; x=3; print x;"
issue, = lint(source)
assert issue.code == "unused-value"
assert source[issue.span.start:issue.span.end] == "x"
print(issue.render(source))
```

The unused value is the initial zero. The assignment of three is read and also returned in the final bindings. For the actual chain of operations that produced a value on one execution, use [why](why.md).
