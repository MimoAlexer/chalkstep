# Trace one computed value

Run `python3 -m chalkstep debug examples/gcd.chalk < examples/why.txt`. The [script](../examples/why.txt) pauses when the program stores its first remainder, asks `why remainder`, then finishes the calculation and asks `why output 1`.

The explanation ends with these four steps at the first pause.

```text
  #13  pc=12  5:21  LOAD 0 = 1071  <- #3
  #14  pc=13  5:25  LOAD 1 = 462  <- #6
  #15  pc=14  5:23  MOD = 147  <- #13, #14
  #16  pc=15  5:9  STORE 2 = 147  <- #15
```

Read left to right. Step 15 ran instruction 14, the percent sign on line 5 at column 23. It took its left operand from step 13 and its right operand from step 14. The result, 147, became the value of slot 2 at step 16.

The completed program prints 21. Its explanation includes step 15 again. It also includes step 33, where the **same instruction** calculated 462 % 147 = 21. A step number distinguishes individual visits to one instruction. The final iteration computes zero to end the loop. That zero never becomes an operand of the printed answer, so it is absent from the explanation.

## Diagnose an error

```sh
python3 -m chalkstep debug examples/fault.chalk
```

Type `continue`. The division failed before it changed the stack. Type `why stack 1` to inspect the divisor and `why stack 0` for the dividend. The divisor came from the declaration of units on line 2. The dividend came directly from the literal 6.

| Query | Value |
| --- | --- |
| `why branch N` | Condition consumed at one retained jump step, listed by [decisions](decisions.md) |
| `why NAME` | Current visible binding, including shadowing |
| `why slot N` | Initialized slot, numbered from zero |
| `why stack N` | Stack entry, numbered from zero at the bottom |
| `why output N` | Nth print still in the logical output, numbered from one |

These queries work before and after HALT, at any pause and after `back` or `prev`. Results use the logical step numbers of the current execution. Rewinding past a print removes that output. A saved [session](sessions.md) recreates the retained history on restore.

## Use in an embedder

```python
from chalkstep import Machine, compile_source

source = "input base; let twice = base + base; print twice;"
vm = Machine(compile_source(source), inputs={"base": 7}, history=64)
vm.run()
result = vm.why(output=1)
assert result.complete and result.value == 14
assert result.nodes[-1].op == "PRINT"
assert [n.op for n in result.nodes].count("INPUT") == 1
print(result.render())
```

Select exactly one of `name=`, `slot=`, `stack=` and `output=`. The immutable result contains the target label, value, root step, chronological nodes and a possible truncation reason. Each node exposes its step, PC, opcode, argument, source span, line, column, value and operands. The corresponding `parents` tuple links those operands to earlier step numbers. Use `result.report()` for a JSON-compatible record.

The debugger retains 4,096 instructions by default. Python callers opt in with `history=N`. A query returns at most 64 contributing instructions by default. Set `max_nodes` from 1 to 1,024 in Python. The newest contributing steps take priority. An incomplete explanation has `complete == False` and `truncated_by` equal to `history` or `max_nodes`. The target's value remains available. A missing producer has step `None` and appears as `? (value)` in text. If even the defining operation has been evicted, the root is `None` and there are no nodes.

## How it works

The query reads the existing undo log in reverse order. It tracks needed slots and stack positions, using verified stack heights to map an operation's result back to its ordered inputs. A LOAD asks for the latest write to its slot. Multiple reads can share that write, so the result is a directed acyclic graph. The search stops when every dependency is explained, the log ends or the query reaches its node cap. It charges no guest steps, runs no instructions and adds no recording work to the VM.

A value explanation follows data dependencies. For a branch whose condition controlled which statements ran, use `decisions` and select the branch step directly. Optimized execution can show a folded literal at the original operator's source location. For all possible producers at a PC, see [static control flow](flow.md).
