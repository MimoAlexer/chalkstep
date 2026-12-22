# Which instruction belongs to this character?

The [squared distance program](../examples/functions.chalk) contains one multiplication. The compiler inlines `square` twice. Start at the `*` on line 2, column 18.

```sh
python3 -m chalkstep locate examples/functions.chalk 2:18
python3 -m chalkstep locate examples/functions.chalk 3:50 --json
python3 -m chalkstep debug examples/functions.chalk --input x=3 --input y=4 < examples/locate.txt
```

The first command identifies two MUL instructions. The second starts at the name of the second call to `square`. The [debugger script](../examples/locate.txt) runs the same lookup on the loaded program, sets both address breakpoints and visits the two multiplications.

| PC | Entry stack | Caller of square | Stack after one step |
| --- | --- | --- | --- |
| 21 | 3, 3 | line 3, column 32 | 9 |
| 30 | 9, 4, 4 | line 3, column 50 | 9, 16 |

The verified height at PC 30 is three. The first square is still waiting on the stack while the second is computed. When the program finishes, the sum is 25. You can also type `locate 2:18` and `break-pc 30` in the debugger.

## Interpreting matches

* **Instructions** include every opcode whose recorded span covers the cursor, apart from the markers listed separately. The `stack` value is the verified depth on entry. Supply inputs to the debugger to see actual values.
* **Markers** list MARK and SITE records. A whole statement span may include spaces and subexpressions. The same position can therefore match several nested markers.
* **Call targets** identify inline SITE addresses when the cursor covers the name at a call site. For example, 3:50 yields target 27 and a CLEAR at PC 31. Stopping at 27 puts you at the function entry after argument binding. Stopping at 31 shows the result just before parameter cleanup.
* **Frames** explain the callers of every hit. Each row links to its parent by SITE address. The range includes the entry address and excludes the end. Parameter stores before the entry belong to the caller. Frame data is optional in saved programs and assembly.

Coordinates count Unicode code points from one. A tab counts once, LF ends a line, and a CR before LF also occupies a column. Byte offsets are never used. A line's final cursor may point to its newline, or to the end of the file on the last line. A nonempty span includes its start and excludes its end. A zero-width anchor matches only its own offset. This makes the compiler's HALT visible at EOF.

Valid positions can have no matches. For example, a standalone comment before the first statement has no associated instructions. An invalid coordinate is diagnosed. Lookup never moves to a neighboring line or substitutes a nearby instruction.

## Use the exact build

```sh
printf 'print (2 + 3) * 4;' | python3 -m chalkstep locate - 1:10
printf 'print (2 + 3) * 4;' | python3 -m chalkstep locate - 1:10 --optimize
printf 'print (2 + 3) * 4;' | python3 -m chalkstep locate - 1:15 --optimize
```

The first query maps `+` to ADD. Constant folding leaves only the enclosing MARK at that character. The `*` position maps to PUSH 20 in the optimized build. Use [optimize](optimization.md) to see why the expression changed. For a saved file supply `--bytecode` to query its embedded source and exact PCs. For an assembly listing use `--asm`. Lookup trusts verified spans as mapping metadata. It never executes the program.

## Embedding

```python
from pathlib import Path
from chalkstep import AddressMap, Machine, compile_source

source = Path("examples/functions.chalk").read_text(encoding="utf-8")
program = compile_source(source)
index = AddressMap(program)
vm = Machine(program, inputs={"x": 3, "y": 4})
for instruction in index.locate(2, 18).instructions:
    vm.add_pc_breakpoint(instruction.pc)

assert vm.resume() == "breakpoint" and vm.stack == (3, 3)
assert vm.resume() == "breakpoint" and vm.stack == (9, 4, 4)
assert index.locate(3, 50).calls == (27,)
assert vm.run().output == (25,)
```

For one query call `locate(program, line, column)`. For repeated queries reuse the verified `AddressMap`. Its balanced interval index stores one entry per instruction span and call name. It skips subtrees that start after or end before the requested position. Overlapping spans remain separate, without allocating a list for every covered character. Results are immutable and sorted by PC within each group. Use `.report()` for detached, JSON-friendly data.
