# Follow a loop exit

[skip.chalk](../examples/skip.chalk) sums the odd numbers between 1 and 10. It skips even candidates with `continue;` and leaves the loop with `break;` when it reaches 11. The result is 25.

```sh
python3 -m chalkstep run examples/skip.chalk
python3 -m chalkstep debug examples/skip.chalk < examples/skip.txt
python3 -m chalkstep disasm examples/skip.chalk
```

The [script](../examples/skip.txt) first sets a breakpoint on line 11. At the first `continue;`, the visible variables are n = 2, total = 1 and candidate = 2. Type `next` to jump to line 4. The local candidate has gone out of scope. Type `prev` and candidate reappears at line 11.

Continue to the `break;` on line 8. It sees candidate = 11, n = 11 and total = 25. The next statement is the print on line 15. The n and total variables survive both transfers.

## Read the instructions

| Source | Entry PC | Cleanup PC | Jump PC | Destination |
| --- | ---: | ---: | ---: | --- |
| Line 11, continue | 32 | 33 | 34 | PC 6, loop guard |
| Line 8, break | 22 | 23 | 24 | PC 42, print |

Each entry is a MARK, which gives the debugger a stop before any variable changes. The CLEAR removes candidate from slot 2. The jump returns to the guard or leaves the loop. All three opcodes count against the budget. Use `watch candidate` to observe each change of binding.

## Predict the nested case

```text
let n = 0;
while n < 2 {
    n = n + 1;
    let inner = 0;
    while 1 {
        inner = inner + 1;
        if inner == 1 { continue; }
        break;
    }
    print 10 * n + inner;
}
```

The output is 12 and 22. The two transfers belong to the inner loop. Its guard runs twice during each outer iteration. The inner variable belongs to the outer block and remains visible for the print.

The compiler collects active declarations as it visits the source. For either transfer it emits CLEAR in reverse declaration order, from the current block out to the loop body. It never clears a declaration that has yet to execute on this path. The compiler patches forward exit jumps once it knows where the loop ends. A branch whose two arms both leave the current path needs no extra jump at the join. [Bytecode verification](bytecode.md) still requires every instruction to be structurally reachable.
