# Read the stack one operation at a time

To compare values across loop iterations, use a [trace table](table.md) at a source line.

Start with `python3 -m chalkstep walk`. This uses the same [one-line source](../examples/stack.chalk) in the source tree, wheel and portable app.

```text
print 7 - 2 * 3;
```

The VM pushes 7, 2 and 3 in that order. Every row shows what the next instruction consumes and leaves. The rightmost stack entry is the top.

```text
#5  pc=4  MUL  @1:13  *
    [7, 2, 3] -> [7, 6]    2 * 3 = 6
#6  pc=5  SUB  @1:9  -
    [7, 6] -> [1]    7 - 6 = 1
#7  pc=6  PRINT  @1:1  print
    [1] -> []    Print 1
```

A multiplication takes only the last two values. The 7 survives until the subtraction. To examine just the multiplication, run `python3 -m chalkstep walk --start 5 --count 1`. Now run `python3 -m chalkstep walk --optimize` from the beginning. The compiler has already computed the constant expression. Step 2 is PUSH 1, and the entire program takes four steps instead of eight. A page beginning at step 5 would be empty.

Use [`walk --statements`](statements.md) to see one row per source statement visit with the corresponding instruction range.

## Step numbers and instruction addresses

```sh
python3 -m chalkstep walk examples/gcd.chalk --start 12 --count 5
python3 -m chalkstep walk examples/gcd.chalk --start 17 --count 12
python3 -m chalkstep walk examples/functions.chalk --input x=3 --input y=4 --start 19 --count 14
python3 -m chalkstep walk examples/sum.csa --asm --input n=5 --count 12
```

Step 12 starts the first remainder calculation in Euclid's algorithm. The program counter, or PC, is 11. At step 15, MOD leaves 147. At step 16, STORE moves it into the variable `remainder`. Each loop iteration revisits the same instruction addresses at later step numbers. Use `--start` with the step number shown in the footer. Use the PC for a [debugger address breakpoint](addresses.md) instead.

The function example shows two copies of the same multiplication in `square`. Look at the lower stack entries during the second multiplication to see where the first result is kept.

## Inspect an interrupted run

```sh
python3 -m chalkstep walk examples/countdown.chalk --input n=4 --output-limit 2 --count 100
```

The first two prints commit. The third PRINT is refused, leaving its operand unchanged. The diagnostic displays the next attempted step. The committed count in the footer is one less. A page that stops before a fault makes no claim about later steps.

* The default page holds 20 instructions and the maximum is 256. Run again with `--start N` to replay the deterministic prefix and show another page. Each run charges skipped instructions and prints against the same limits as visible ones.
* If execution ends before the requested start, the page contains no rows and reports the halt or fault. The last output and number of prints refer to the whole executed prefix.
* `--json` preserves the full stack in every row. Text abbreviates stacks deeper than six entries and displays at most 64 source characters. Guest output is part of the report.
* Use `--bytecode` for either saved format. Use `-` to read a program from stdin. A successful halt or partial page returns 0, a guest fault returns 1 and invalid options or file errors return 2.

## Get a page in a host

```python
from chalkstep import compile_source, walk

program = compile_source("print 7 - 2 * 3;")
page = walk(program, start=5, count=1)
assert page["rows"][0]["before"] == [7, 2, 3]
assert page["rows"][0]["after"] == [7, 6]
assert page["next_step"] == 6
```

Each row extends the [trace schema](traces.md) with a short `note`, a safe source excerpt and the innermost recorded function name. The public function returns the same dictionary as `--json`. For live, resumable stepping use the [stream controller](control.md) or a persistent `Machine`.
