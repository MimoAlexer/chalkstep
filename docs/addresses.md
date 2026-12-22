# Stop before an opcode

For a source breakpoint you might ask which assignment ran. For an instruction breakpoint you might ask which two numbers the machine is about to add.

## Inspect the first two additions

Use the [assembly loop](../examples/sum.csa) directly. It computes 1 + 2 + … + n by counting down from n.

```sh
python3 -m chalkstep debug examples/sum.csa --asm --input n=10 --break-pc 13
```

Type `code 13` to list nearby instructions. In this program, address 13 holds ADD. The in column predicts that two values must already be on the stack. The star marks the address breakpoint. Type `continue`, then `code`. The current instruction is marked with an arrow. Compare the predicted depth with the debugger's live stack, which contains 0 and 10. Use `why stack 0` and `why stack 1` to trace the operands.

Try [`predict 10` and `preview`](predict.md) to check your result before committing the instruction. Type `step` to perform the addition. Only 10 remains on the stack. Type `continue` again. At the same PC on the next iteration, the operands are 10 and 9. Remove the stop with `delete-pc 13` and finish with `continue`. The program prints 55. Replay the [whole session](../examples/addresses.txt) by adding `< examples/addresses.txt` to the original command.

## Locate an address

If you have a source line and column, use [`locate LINE:COLUMN`](locate.md) to get the corresponding PCs without changing the machine.

The bytecode listing is specific to the program you are running. Optimization and assembly edits may change PC numbers. The `code` command uses the verified program already in memory and never changes execution state.

* `code` shows the current instruction and up to three neighbors on each side. `code PC` centers the display elsewhere without moving.
* `break-pc PC` stops immediately before the instruction. `delete-pc PC` removes that stop. PCs start at zero. Every verified instruction is eligible, including an empty program's HALT.
* The debugger accepts repeatable `--break-pc PC` options with source, `--bytecode` or `--asm`. Assembly is resolved and verified before debugging. You can set an address breakpoint even if your listing has no MARK instructions.
* An unconditional address breakpoint takes precedence over any line condition at the same PC. Continuing from it advances past that stop once. A watched write can still stop first, immediately after the write. `reverse` searches address stops too.
* Saved sessions containing address stops use `chalkstep-session/3` or, with an explicit [output limit](output.md), `chalkstep-session/4`.

## Python

```python
from chalkstep import Machine, assemble, restore_session, save_session

program = assemble("PUSH 6\nPUSH 7\nMUL\nPRINT\nHALT")
vm = Machine(program, history=20)
vm.add_pc_breakpoint(2)
assert vm.resume() == "breakpoint"
assert vm.stack == (6, 7)
assert vm.verification.heights[vm.pc] == len(vm.stack)
vm = restore_session(save_session(vm))
assert vm.resume() == "halt"
assert vm.output == (42,)
assert vm.reverse_continue() == "breakpoint"
assert vm.pc == 2
vm.remove_pc_breakpoint(2)
```

The [assembly guide](assembly.md) also demonstrates how a bad stack join is rejected before a session can start.
