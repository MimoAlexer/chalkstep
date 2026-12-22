# Work one entry at a time

Start `python3 -m chalkstep repl`. Statements can omit their final semicolon at the prompt. A bare expression prints its result. Use [`:last`](postmortem.md) after a failed entry to inspect the instruction and its operands. Use [a constant](constants.md) to save a read-only value. `:vars` shows which bindings are read-only. Enter the following lines in order.

```text
let n = 6
let product = 1
while n > 1 {
    product = product * n;
    n = n - 1;
}
product
:vars
product = 0
:undo
product / 6
:source
:quit
```

This session prints 720 and 120. You can run the [same session](../examples/factorial.repl) with `python3 -m chalkstep repl < examples/factorial.repl`. Program output goes to stdout. The prompt, commands, state and diagnostics go to stderr.

Parentheses and braces continue the current entry until balanced. A malformed line inside a pasted block stays in that entry. The console rejects the whole block together, including later lines. Type `:cancel` on a line of its own to discard an unfinished entry. Use ordinary semicolons inside blocks. Place an else clause on the same line as its preceding closing brace, as in `} else {`. Each successful entry sees the values committed by its predecessors.

## Reuse a formula

Start a fresh console or type `:reset`. Enter `fn square(x) = x * x` and then `square(7)`. The result is 49. Function definitions go in separate entries at the start of a console session. Each becomes available to later entries until undone. A fault inside a function identifies the corresponding position in `:source`. Use [functions.repl](../examples/functions.repl) for a longer experiment.

## Experiment safely with an entry

Type `let x = 7` and then `x = 99; print 42; assert 0;` on **one line**. The second entry fails as a unit. The value 42 is withheld and evaluating x still prints 7. Earlier statements committed on separate lines remain in effect.

An entry compiles as ordinary Chalkstep with the existing variables supplied as named integer inputs. The synthetic declarations never appear in exported source or error locations. The console uses `let` for new values. Programs requiring explicit input declarations should use the normal run or batch commands.

| Command | Effect |
| --- | --- |
| `:cancel` | Discard an unfinished entry, retaining previous values |
| `:vars` | Show committed variables and remaining work |
| `:undo` | Remove the last successful entry, including a bare expression |
| `:source` | Show the combined source with line numbers |
| `:save FILE` | Write the combined program to a new file |
| `:disasm` | Disassemble that program without running it |
| `:reset` | Clear entries, variables and counters |
| `:help`, `:quit` | Show commands or exit |

Console commands are host actions. Only feed trusted command scripts into the prompt. Use `run` for a language program. The guest language itself cannot issue console commands or write files. The save command refuses to overwrite. A session reports status 1 on exit if any entry or console command failed, even if later entries succeeded.

## Embed the console

```python
from chalkstep import Console, run

shell = Console(limit=100, total_limit=1000)
shell.submit("let n = 6")
shell.submit("n = n * 7")
assert shell.submit("n").output == (42,)
assert run(shell.source).output == (42,)
shell.undo()
assert run(shell.source).output == ()
```

`submit` accepts one complete entry, raises ChalkError on a language fault and returns a Result on success. `variables` is a detached snapshot. The console keeps up to 256 entries that together fit the program's source, bytecode and slot limits. Even in optimized mode the console checks the size of the unoptimized export so it compiles with default options. Use `--limit` for the per-entry budget and `--total-limit` for the whole session between resets. Failed runtime attempts consume committed work. Undo does not refund it. Running exported source is a separate execution with its own budget.
