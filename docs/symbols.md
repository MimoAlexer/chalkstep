# Which price does this line read?

Open [the scope example](../examples/scopes.chalk). Line 4 introduces a discounted price inside a block.

```text
    let price = price - 2;
```

Check the two identifiers separately. Line and column numbers start at one.

```sh
python3 -m chalkstep symbols examples/scopes.chalk 4:9
python3 -m chalkstep symbols examples/scopes.chalk 4:17
```

The left price declares slot 2 on line 4. Its only use is on line 5. The right price reads slot 0 from line 1. Its value is 8. A local variable becomes visible **after** its initializer, so the calculation puts 6 into slot 2.

You may choose any character of an identifier. Without a location the command lists every declaration in source order. With one, it also lists individual reads, writes and calls. Use `--json` to get the declaration and all uses together, including their half-open character spans.

## Give the local a different name

```sh
python3 -m chalkstep rename examples/scopes.chalk 4:9 sale_price -o sale.chalk
python3 -m chalkstep run sale.chalk
```

Only the local declaration and its use on line 5 change. The output is still 18 and 24. The output option creates a new file exclusively. Without it, the command writes UTF-8 source to stdout. All text outside the selected name tokens stays intact, including comments, indentation, CRLF and a missing final newline.

Now try a name that would change the calculation.

```sh
python3 -m chalkstep rename examples/scopes.chalk 4:9 units
```

The compiler could accept the proposed source. But the multiplication on line 5 would read the new local units twice. The tool rejects the edit and points at the reference that would change. This applies in skipped branches as well.

## Use the index in Python

```python
from chalkstep import SourceIndex, rename, run

source = "let amount=7; { let amount=amount+1; print amount; }"
index = SourceIndex(source)
outer, inner = index.symbols
assert index.find(1, 28) is outer
assert inner.slot == 1
changed = rename(source, 1, 21, "next_amount")
assert run(changed).output == (8,)
```

A Symbol has a name, kind, declaration, tuple of uses and slot number (None for a function). Each occurrence has a role, line, column and Span. Function names, parameters, inputs, constants and local variables are indexed, even when optimized execution would omit them. The index describes the original text. Build a new index for revised text because columns may have changed.

The rename operation proposes replacements only at the chosen declaration and its uses. It compiles and verifies the candidate, then compares every occurrence's role and binding identity in source order. Variable slots and function declaration order are independent of spelling. Two same-named variables in separate scopes remain distinct. A changed binding or an invalid candidate raises ChalkError before a destination file is created.

Renaming an input changes the name the host must supply. Renaming a top-level variable changes the corresponding key in the final globals. Update any external input rows, expected bindings, debugger commands and line-and-column references separately. A saved session or bytecode file retains its original source. Recompile after editing.
