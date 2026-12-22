# Five follow-up programming challenges

Each challenge includes a starter, a named set of checks and two hints. Try solving it before looking at the worked solution. Use `learn ID --list-cases` to see case names and inputs without revealing the answers. To work with your own files, use the [workbook commands](workbook.md).

## Find a double count

A store offers a promotion on item numbers divisible by 3 or 5. Find the sum of those numbers from 1 through a supplied limit. Qualifying for both promotions still counts once.

```sh
python3 -m chalkstep learn multiples --init my-sum.chalk
python3 -m chalkstep learn multiples --list-cases
python3 -m chalkstep learn multiples --check my-sum.chalk --case "First overlap"
```

At 15, the numbers are 3, 5, 6, 9, 10, 12 and 15. They sum to 60. The supplied starter prints 75. The check exits 1. To see why, use the [debugger script](../examples/overlap.txt) with the original starter.

```sh
python3 -m chalkstep debug my-sum.chalk --lesson multiples --case "First overlap" < examples/overlap.txt
```

A conditional breakpoint pauses when n becomes 15, with 45 already in the total. Two writes follow in a single iteration.

```text
total (slot 1) changed at pc=41 from 45 to 60
total (slot 1) changed at pc=53 from 60 to 75
FAIL  First overlap  output[0]  expected 60, got 75
```

Make the loop contribute at most once per iteration. If you use `continue`, check that the counter always advances. Run the isolated check again, then repeat it without `--case` to check all twelve inputs.

## Separate a rule from its exceptions

```sh
python3 -m chalkstep learn leap --init year.chalk
python3 -m chalkstep learn leap --check year.chalk --case "Century 1900"
python3 -m chalkstep debug year.chalk --lesson leap --case "Century 1900"
```

In the debugger, try `break 1`, `match`, `frames` and `finish`. The helper can answer its divisibility question correctly even when the surrounding rule is incomplete. Compare the expected behavior of years 1900 and 2000.

## Compare without overflow

```sh
python3 -m chalkstep learn median --init middle.chalk
python3 -m chalkstep learn median --check middle.chalk --case "Largest twice"
python3 -m chalkstep tree middle.chalk
```

The median is the value in the middle after sorting. Three signed 64-bit inputs can overflow if you add them before subtracting the extremes. Work only with inclusive comparisons. The tree shows which parameter each read uses. Test both orders of the endpoints and all cases where two values are equal.

## Find the fewest packs

```sh
python3 -m chalkstep learn packs --init order.chalk
python3 -m chalkstep learn packs --check order.chalk --case "Backtrack three times"
```

Try filling 35 units using packs of size 7 and 10. Starting with three 10-packs leaves five units. What is left after removing one, two and three 10-packs? At 70 units, ten 7-packs and seven 10-packs both work. Which uses fewer packs? If two exact packings differ by seven 10-packs, they differ by ten 7-packs in the other direction. Use that fact to explain why a descending search can stop at its first solution.

## Stop one loop and continue another

```sh
python3 -m chalkstep learn table --init cells.chalk
python3 -m chalkstep learn table --check cells.chalk --case "Cut within a row"
```

For four rows, five columns and a cap of eight, sum the even products at most eight in each row.

| Row | Products | Values included | Sum |
| ---: | --- | --- | ---: |
| 1 | 1, 2, 3, 4, 5 | 2, 4 | 6 |
| 2 | 2, 4, 6, 8, 10 | 2, 4, 6, 8 | 20 |
| 3 | 3, 6, 9, 12, 15 | 6 | 6 |
| 4 | 4, 8, 12, 16, 20 | 4, 8 | 12 |

Products in one row increase as you move right. An odd value can be followed by an even one, but a value above the cap can never be followed by an eligible one. Decide which case calls for `continue` and which for `break`. Recheck zero rows and zero columns. One should produce no output and the other one zero per row.
