# Guard a division inside a function

A function can choose one of two integer expressions with `test ? yes : no`.

```text
fn quotient(n, d) = d ? n / d : 0;
```

When `d` is zero, the function returns zero and never executes DIV. With a nonzero denominator, it returns the signed quotient. The value of the selected arm stays intact, including a negative result.

```sh
python3 -m chalkstep run examples/shares.chalk --input amount=17 --input parts=3
python3 -m chalkstep run examples/shares.chalk --input amount=17 --input parts=0
python3 -m chalkstep run examples/shares.chalk --input amount=-17 --input parts=3
python3 -m chalkstep test examples/shares.chalk examples/shares.tests.json --require-complete
```

The [example](../examples/shares.chalk) prints a share followed by its sign. The three runs print 5 and 1, then 0 and 0, then −5 and −1. The six [test cases](../examples/shares.tests.json) cover all six conditional outcomes. They include the remaining overflow case of the minimum integer divided by −1. Guarding against zero cannot prevent that overflow.

## Read nested choices

```text
fn sign(n) = n < 0 ? -1 : n > 0 ? 1 : 0;
```

The outer test is `n < 0`. Only a nonnegative value reaches the second test. You can spell out the grouping as `n < 0 ? -1 : (n > 0 ? 1 : 0)`. The conditional binds more loosely than all binary operators. In `a || b ? 7 : 9`, the test is the entire logical OR. Both arms are full expressions and can themselves be nested.

```sh
python3 -m chalkstep tree examples/shares.chalk
python3 -m chalkstep disasm examples/shares.chalk
python3 -m chalkstep walk examples/shares.chalk --input amount=17 --input parts=0 --count 64
```

The syntax tree gives each conditional three children named `test`, `true` and `false`. The compiler maps JZ to the question mark. JZ consumes the test. Zero takes the false branch. Otherwise the true branch runs and JUMP at the colon skips the false branch. Each path leaves one integer, so the stack heights agree at the join. The walkthrough follows only the chosen instructions.

## Check evaluation order

A conditional is lazy in the two alternatives. A function call still evaluates every argument from left to right before entering the function. For example, this program faults at division before the body runs.

```text
fn choose(flag, a, b) = flag ? a : b;
print choose(0, 1 / 0, 7);
```

In contrast, `print 0 ? 1 / 0 : 7;` prints 7. The unused expression must be syntactically valid and all names need to resolve, so `print 0 ? unknown : 7;` fails before execution. Constant optimization can remove an alternative only when the test folds safely. A faulting test is preserved even if both alternatives are identical.

The expression also works in debugger probes. At the start of `quotient`, use `value d ? n / d : 0` to predict the result without changing the paused VM.
