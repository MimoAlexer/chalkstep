# Ask for one checked edit

Run this command from the project root.

```sh
python3 -m chalkstep check examples/typo.txt --suggest
```

The [broken source](../examples/typo.txt) has one misspelling. Its
diagnostic points to line 3, column 7 and includes these lines.

```text
  suggestion at 3:7  replace 'toatl' with 'total'
  Only one visible name is a single edit away.
```

The command exits 1 because the submitted source still fails. Copy
the edit yourself, then run the revised file. It should print 42.
No file is changed and no guest code runs during checking.

## What qualifies

Chalkstep considers one compiler error. When a name cannot be resolved,
the compiler retains only the names visible at that point. A call looks
for earlier functions. Names inside a function body come from that
function's parameters. A normal expression sees the active lexical
scopes, with a shadowed spelling counted just once.

Exactly one candidate must be one insertion, deletion, substitution or
adjacent swap away. Given `let cat=2; let cot=3; print cut;`, both names
qualify. Chalkstep withholds the hint.

Other hints can insert a missing `;`, `)`, `}` or `:`, distinguish `=` from
`==` or double a lone `&` or `|`. An inserted delimiter goes immediately
after the previous token, before any comment or newline.

The complete proposed program must compile and pass verification in the
selected optimization mode. There is at most one additional compilation.
A valid proposal can still do the wrong calculation, fail at run time or
loop forever. Decide whether it matches your intent.

## Embedding

```python
from chalkstep import suggest

bad = "let price=6; print pirce;"
edit = suggest(bad)
assert edit is not None and edit.replacement == "price"
assert edit.apply(bad) == "let price=6; print price;"
```

`suggest` returns `None` for valid programs and for errors with no checked
edit. A suggested edit is immutable. Its `apply` method returns new text
and rejects any revision of the input, even a change elsewhere in the file.
Use `edit.report()` for a JSON-compatible dictionary.

With `check --suggest --json`, a failed source check includes a
`suggestion` key. It is either null or an object containing the original
and replacement strings, a reason, zero-based half-open `start` and `end`
character offsets and one-based `line` and `column`. An insertion has equal
start and end offsets. The error and edit can have different locations.
Without `--suggest`, the diagnostic schema is unchanged. Assembly and
bytecode diagnostics have their own [validation evidence](failures.md).
