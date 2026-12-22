# Compact binary bytecode

Use JSON when you want to read every field directly. For a smaller self-contained file, use the binary encoding. Both represent the same verified `Program`, including its original source text, label, slots and inline call table.

```sh
python3 -m chalkstep compile examples/functions.chalk --binary -o distance.csb
python3 -m chalkstep verify distance.csb
python3 -m chalkstep exec distance.csb --input x=3 --input y=4
python3 -m chalkstep locate distance.csb 2:18 --bytecode
python3 -m chalkstep convert distance.csb --to json -o distance.chb
python3 -m chalkstep compare distance.chb distance.csb --bytecode --range x=-2..2 --range y=-2..2
```

The execution prints 25. The multiplication lookup identifies PCs 21 and 30 in both forms. The comparison agrees on all 25 input pairs. Use `convert FILE --to binary -o NEW` to go the other way. The assembler also accepts `--binary`. All three writers refuse to overwrite an existing file.

`exec`, `verify`, `convert` and every `--bytecode` consumer inspect the first byte. Hex 89 selects binary exclusively. All other inputs must be UTF-8 [JSON bytecode](bytecode.md). The filename extension does not influence decoding. A source command still treats its input as source. Session and trace formats are unchanged.

## Find an instruction in the file

With `distance.csb` from the first example, look up the two compiled copies of the multiplication in `square`.

```sh
python3 -m chalkstep bytes distance.csb
python3 -m chalkstep bytes distance.csb --pc 21
python3 -m chalkstep bytes distance.csb --offset 333
python3 -m chalkstep bytes distance.csb --pc 30 --json
```

The default report shows how the 432 file bytes are divided among strings, tables and counts. The exact path spelling used at compilation is part of the label. Changing that spelling or converting line endings can shift these byte offsets.

```text
[332,335)  10 3e 01  pc=21  MUL  stack=2->1  @2:18
  [332,333)  10  opcode=16
  [333,334)  3e  span_start=62
  [334,335)  01  span_length=1
```

File byte 333 contains the hexadecimal value 3e, or 62. The source character at offset 62 is the multiplication sign. The second copy at PC 30 starts at byte 366 and has the same three bytes. It starts with three stack values because the first result is still present. Stack heights are supplied by the verifier.

Use `--offset` on any byte, including inside a UTF-8 character or a multibyte integer. The report returns the entire enclosing record. An instruction lookup shows each field, with its decoded value and half-open byte range. The `literal` value is signed after ZigZag decoding. Jumps show the destination PC and file byte. A frame lookup shows the SITE and exclusive end PC. Use `--all` for a compact listing without per-field rows. Text and JSON limit long records to 24 hexadecimal bytes and string previews to 64 characters.

```python
from pathlib import Path
from chalkstep import BinaryMap

index = BinaryMap(Path("distance.csb").read_bytes())
assert index.at(333) == index.instruction(21)
assert index.program.code[21].op == "MUL"
assert index.proof.heights[21] == 2
assert index.report(pc=30)["records"][0]["start"] == 366
```

The constructor validates the full binary program once. The immutable records in `index.records` partition the file. Lookup takes constant time by PC and logarithmic time by byte offset. Use `index.report(include_all=True)` for the same detached data as `--all --json`. Invalid programs raise `ChalkError` and invalid selectors raise `ValueError`. Inspection never runs guest instructions.

## CSB version 1

A record starts with five bytes `89 43 53 42 01`. The middle three bytes spell CSB. The final byte is the format version. The following fields occur in order, with no padding or trailer.

| Field | Encoding |
| --- | --- |
| Program name | String |
| Source | String |
| Slots | Unsigned count followed by that many strings, in slot order |
| Instructions | Unsigned count followed by instruction records, in PC order |
| Frames | Unsigned count followed by call records, in SITE order |

An unsigned integer uses the shortest unsigned LEB128 representation. Each byte contributes seven bits, least significant group first. Its high bit signals another group. For example, 127 is `7f` and 128 is `80 01`. Zero is `00`. An overlong zero such as `80 00` is invalid. No integer exceeds 64 bits or ten bytes. Each field must also fit its own narrower limit.

A string is an unsigned **byte length** followed by exactly that many bytes of strict UTF-8. A source span is an unsigned start and unsigned length counted in Unicode code points. Its end is excluded. A call record is the SITE PC, exclusive end PC and a span for the call name.

Each instruction starts with a **single opcode byte**, followed by its operand when applicable and its source span. These are fixed hexadecimal IDs.

| ID | Op | ID | Op | ID | Op |
| --- | --- | --- | --- | --- | --- |
| 00 | HALT | 09 | JUMP | 12 | MOD |
| 01 | MARK | 0a | JZ | 13 | EQ |
| 02 | PUSH | 0b | NEG | 14 | NE |
| 03 | LOAD | 0c | NOT | 15 | LT |
| 04 | STORE | 0d | BOOL | 16 | LE |
| 05 | CLEAR | 0e | ADD | 17 | GT |
| 06 | INPUT | 0f | SUB | 18 | GE |
| 07 | PRINT | 10 | MUL | 19 | SITE |
| 08 | ASSERT | 11 | DIV | | |

* LOAD, STORE, CLEAR and INPUT carry an unsigned slot index.
* JUMP and JZ carry an unsigned absolute instruction index.
* PUSH carries a signed 64-bit integer mapped to an unsigned value by ZigZag encoding. For nonnegative x write 2x. For negative x write −2x − 1. Thus 0, −1, 1, −2 and 2 map to 0, 1, 2, 3 and 4. Encode that result using the same unsigned LEB128 rule.
* Other instructions omit the operand entirely.

## Decode a record by hand

This program has an empty name, empty source, no slots and three zero-width instruction spans.

```text
89 43 53 42 01
00 00 00
03
02 03 00 00
07 00 00
00 00 00
00
```

After the count 03, the first instruction is PUSH with operand 03, which decodes to −2. PRINT consumes the integer and HALT ends the program. The final zero is the empty frame table.

```python
from chalkstep import Machine, decode_program, dumps, pack, unpack

blob = bytes.fromhex("89 43 53 42 01 00 00 00 03 02 03 00 00 07 00 00 00 00 00 00")
program = unpack(blob)
assert pack(program) == blob
assert decode_program(dumps(program).encode("utf-8")) == program
assert Machine(program).run().output == (-2,)
```

## Limits and size

Binary input is capped at 2 MiB. The decoder bounds lengths and counts, rejects invalid encodings and trailing bytes, then runs the full [stack and control-flow verification](bytecode.md). The encoder also verifies before writing. Mapping metadata can still be edited by an author. Treat the embedded text and label as untrusted descriptions until you have checked their origin.

Run `python3 -m tools.byte_sizes` to compare complete files for all twelve workbook solutions, using each exercise ID plus `.chalk` as the label. The script verifies that decoding either form reconstructs every original program. In this corpus the JSON files total 15,844 bytes and binary files total 5,126 bytes, a reduction of 67.6%. The ratio depends on the size and character set of the source as well as the instructions.
