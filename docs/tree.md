# Follow an expression from source to a tree

Open [grouping.chalk](../examples/grouping.chalk). Both print statements contain the same numbers, function and arithmetic operators.

```text
print 20 - 3 * double(x);
print (20 - 3) * double(x);
```

What will each line print if x is 2? First inspect the star on line 4.

```sh
python3 -m chalkstep tree examples/grouping.chalk 4:14
```

```text
#0  program  @1:1  [0,129)
  #7  print  @4:1  [75,100)
    #8  value binary -  @4:10  [81,99)
      #10  right binary *  @4:14  [86,99)
```

The multiplication sits on the right side of the subtraction. The program doubles 2, multiplies by 3 and subtracts 12 from 20.

Now look at the subtraction on line 5.

```sh
python3 -m chalkstep tree examples/grouping.chalk 5:11
python3 -m chalkstep tree examples/grouping.chalk
python3 -m chalkstep run examples/grouping.chalk --input x=2
```

The parenthesized group now supplies the left operand of the multiplication. Subtracting first gives 17, which is multiplied by 4. The two lines print 8 and 68.

## Read the links

Each numbered row represents a node. Indentation shows which node contains it. The role says what it contributes to its parent, such as the left operand, the while test or an argument. The number after `@` is the one-based line and column of the name, keyword or operator. The half-open range covers the entire construct, measured in Unicode characters from the start of the input.

When a name has a declaration, its use links to that row. The two calls to double both point to function #1. The parameter n occupies slot 1, while the input x occupies slot 0. Run `tree examples/scopes.chalk` to see how two declarations with the same spelling receive different slots. Compare the result with [declaration lookup and renaming](symbols.md).

The viewer keeps every explicit grouping pair, including redundant parentheses. Comments and whitespace have no separate nodes. A cursor over them shows the surrounding constructs. To see individual words, comments and punctuation, use [tokens](layout.md).

## Inspect source in Python

```python
from pathlib import Path
from chalkstep import SyntaxTree

source = Path("examples/grouping.chalk").read_text(encoding="utf-8")
tree = SyntaxTree(source)
product = tree.path(4, 14)[-1]
assert product.value == "*"
assert source[product.span.start:product.span.end] == "3 * double(x)"
assert tree.nodes[product.parent].value == "-"
call = tree.path(4, 16)[-1]
assert tree.nodes[call.declaration].value == "double"
```

Use `tree FILE --json` or `tree.report()` for flat preorder rows. Each has an id, parent id, depth, role, kind, optional value, full span, focus span, one-based focus position, optional variable slot and optional declaration id. A position argument filters the report to the enclosing path while keeping the original IDs. Some declaration links may point outside the filtered path. Use the full report to follow those links.

The viewer parses and resolves names once. A call appears once for each written occurrence, independently of how many instructions inlining would produce. Source limits, name rules and expression bounds still apply. To check the entire compiled program, including its combined instruction limit and bytecode validation, use `check FILE`. To follow execution order, try [disassembly](bytecode.md) or a debugger session.
