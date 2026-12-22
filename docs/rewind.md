# Reverse execution and watchpoints

Begin with `python3 -m chalkstep debug examples/gcd.chalk --watch remainder`. Type `continue`. The first watchpoint fires immediately **after** STORE writes 147 into slot 2. The displayed PC is now 16, the next instruction. The change message identifies the writing instruction at PC 15.

Type `back`. The PC moves back to 15, `remainder` becomes unbound and the stack once again contains 147. Type `step` to commit the same STORE. Remove the watchpoint with `unwatch remainder` and run `continue` to reach HALT. Then try `prev`, `output` and `list`. You are back before the final print and the VM's output is empty. Type `continue` to print the answer again and `quit` to exit.

The full example is in [rewind.txt](../examples/rewind.txt).

```sh
python3 -m chalkstep debug examples/gcd.chalk < examples/rewind.txt
```

The terminal receives 21 twice. Its stream is append-only. The VM's current output contains just one 21 after replay. The debugger warns when a rewind has removed output from the simulated program.

To jump directly to a numbered step or search backward for a conditional stop, try the [timeline walkthrough](timeline.md).

## Stop rules

- `break LINE` stops before a statement. `watch NAME` stops after an INPUT, STORE or CLEAR changes any slot named NAME. Repeating the current value does not fire. Binding an unset slot to zero does fire.
- If a watched write is followed immediately by a breakpoint, the first continue reports the write. The next continue reports the breakpoint. Explicit steps and `run()` ignore both.
- `back` or `u` undoes one successful instruction. `prev` or `p` rewinds through the most recent MARK or function-entry SITE. It returns to the start of the current statement from within an expression, or to the previous executed statement from another marker. It follows execution order, including loop backedges.
- Both commands work after a fault or HALT. A failed opcode made no state change and occupies no history entry. At a marker reached by rewinding, continue advances through that marker once.
- `restart` clears the history and restores the input snapshot, keeping watches and breakpoints. `list` shows the current source line with nearby context and breakpoint marks. `output` reports the VM's logical output. EOF or `quit` ends the session.

## Python API

```python
from chalkstep import Machine, compile_source

vm = Machine(compile_source("let x = 4; x = x + 3; print x;"), history=32)
vm.watch("x")
assert vm.resume() == "watchpoint"
assert vm.last_watch.new == 4
assert vm.resume() == "watchpoint"
assert vm.last_watch.new == 7
vm.back()
assert vm.variables == {"x": 4}
assert vm.stack == (7,)
vm.previous_statement()
assert vm.stack == ()
vm.unwatch("x")
assert vm.run().output == (7,)
assert vm.spent > vm.steps
```

The Python default is `history=0`. The CLI debugger retains 4,096 instructions by default. A capacity from 0 to 65,536 is accepted. The oldest entries are discarded first. When there is no earlier statement marker in the retained history, `previous_statement()` raises ValueError without partially rewinding.

Each history entry stores the previous PC, up to two consumed operands and at most one old slot value. The instruction determines how many produced operands to remove and whether to remove a print. Storage scales with the number of retained steps. A single back step takes constant work. Rewinding a statement takes time proportional to its executed length.

`steps` counts instructions in the current program timeline. `spent` counts every committed forward instruction since restart. The limit applies to `spent`. Rewinding never refills the budget. A program that spends its full allowance can be inspected backward, but further forward execution requires a restart.
