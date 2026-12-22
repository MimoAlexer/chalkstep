# Follow the scanner and format a program

The [uneven example](../examples/rough.chalk) sums the squares of the first four positive integers. Try reading the tokens before running it.

```sh
python3 -m chalkstep tokens examples/rough.chalk
python3 -m chalkstep format examples/rough.chalk
python3 -m chalkstep format examples/rough.chalk -o neat.chalk
python3 -m chalkstep format neat.chalk --check
python3 -m chalkstep run neat.chalk
```

The last command prints 30. Both versions compile to the same operations and operands. Reformatting changes the character offsets and can move breakpoints.

## Understand a token

The scanner reports one row for every keyword, identifier, number, operator, punctuation mark and comment, then a zero-width end-of-file token. Each row includes a one-based line and column and a zero-based half-open range. For the first two tokens of line 2, the report is

```text
2:1        [32,34)        id         'fn'
2:4        [35,41)        id         'square'
```

The word fn is contextual. The parser recognizes its special meaning only where a definition is possible. The scanner can therefore treat it as an ordinary identifier. `tokens` also works with an unfinished expression such as `print (`. Characters outside the token alphabet still produce a lexical error.

Use `--json` for an object containing a tokens array. Each token has kind, text, span, line and column. The exact text comes from its range in the source. Whitespace outside comments is skipped. A line comment extends to the next LF, including any preceding CR. A CR in a comment's line ending is normalized when formatting.

## What the formatter does

Each block level adds four spaces. A nonempty block occupies multiple lines. Empty blocks use adjacent braces. Binary operators receive spaces and unary operators stay beside their operand. A trailing comment has two spaces before it. A comment inside an expression can force a line break, with continuation lines indented one extra level.

The formatter keeps the original identifier spelling, decimal digits, parentheses and comment order. It normalizes blank lines and line endings, and ends nonempty output with an LF. It compiles the input and compares the entire lexical sequence again before releasing any formatted text. If the result would exceed the source limit, the command fails without creating the destination.

Without flags the command writes UTF-8 source to stdout. The `-o` option creates a new file and never overwrites an existing one. Use `--check` to report whether a file is already formatted. Its exit status is 0 for unchanged text, 3 for a formatting difference, 1 for an invalid program and 2 for usage or I/O errors. The two options are mutually exclusive.

## Use in Python

```python
from chalkstep import format_source, scan

raw = "let x=2;print x*x;// square"
comment, eof = scan(raw)[-2:]
assert comment.text == "// square"
assert eof.span.start == len(raw)
neat = format_source(raw)
assert neat == "let x = 2;\nprint x * x;  // square\n"
assert format_source(neat) == neat
```

To change the actual spelling of a name while keeping its binding, use [symbol lookup and renaming](symbols.md).
