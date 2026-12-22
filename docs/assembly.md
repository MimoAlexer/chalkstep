# Edit the stack program directly

The compiler and assembler both produce the same verified Program. A short assembly listing exposes each operand, label and stack operation. It can be edited with any plain text editor.

## Run a hand-written loop

```sh
python3 -m chalkstep assemble examples/sum.csa -o sum.chb
python3 -m chalkstep exec sum.chb --input n=10
python3 -m chalkstep debug sum.chb --bytecode --input n=10 --break 12
```

The result is 55. The [assembly source](../examples/sum.csa) sums integers from 1 through n. For n less than one the loop runs zero times. The debugger's current source is the assembly text. Pause at its MARK on line 12, type `continue` twice and compare the values of n and total.

To inspect the operands of ADD without writing a bytecode file, use `python3 -m chalkstep debug examples/sum.csa --asm --input n=10 --break-pc 13`. The [address breakpoint lesson](addresses.md) checks the first two additions.

## Change a compiled program

```sh
python3 -m chalkstep disasm examples/gcd.chalk --asm > original.csa
python3 -m chalkstep assemble original.csa -o rebuilt.chb
python3 -m chalkstep exec rebuilt.chb
```

The rebuilt program still prints 21. Try changing `PUSH 1071` to `PUSH 1072` in the listing and assemble to a new output filename. The program passes structural validation. Its final assertion fails at runtime because the greatest common divisor changed. A valid stack and a correct answer are different properties.

## Label and operand rules

Each nonblank line contains one directive, label or opcode. A double slash introduces a comment. Labels consist of ASCII letters, digits or underscores, start with a letter or underscore and contain at most 64 characters. A colon at the end defines the label at the next instruction. Labels are unique, case-sensitive, and may be referenced before or after their definition.

- Use `.slot name` before the first label or instruction. Slots are numbered from zero in declaration order. Names may repeat to model separate lexical scopes.
- INPUT, LOAD, STORE and CLEAR take a numeric slot index. PUSH takes a signed decimal integer with up to 19 digits.
- JUMP and JZ take a symbolic label. A label needs a following instruction.
- All other [opcodes](bytecode.md) have no operands. The assembler never inserts an implicit HALT, MARK, SITE or CLEAR. Assembly preserves SITE instructions but does not encode the compiler's nested [call ranges](frames.md). Use the bytecode file to keep `frames` and `finish` available.
- There are no macros, substitutions, includes, callbacks or file directives.

Resolving the labels is the second pass. Verification then checks all stack states, jumps, variable initialization, bounds and control flow. Compiler and assembler share these checks.

## Repair a bad join

Run `python3 -m chalkstep check examples/bad_join.csa --asm` to inspect the [two conflicting paths](failures.md) without selecting a destination file.

```sh
python3 -m chalkstep assemble examples/bad_join.csa -o broken.chb
```

The [broken program](../examples/bad_join.csa) takes an input flag. One branch pushes a value, while the other reaches PRINT with an empty stack. The assembler refuses the program before creating the destination. In a copy, replace the MARK immediately after `missing:` with `PUSH 0`. Both branches now reach PRINT with exactly one value. Try flags 0 and 1.

## Embedding

`assemble(text, name)` returns a verified Program. `to_assembly(program)` emits canonical labels such as L12 based on absolute target PCs. The round trip preserves every opcode, argument, slot and control-flow proof. Labels, comments and source spans are regenerated. Store the original `.chb` when the original source map matters.

The normal 65,536-character source limit also applies to assembly. A large program may fit as bytecode but be too long in expanded text form. In that case `--asm` reports a limit error before writing a listing.
