# Read-only bindings

A price list is a good reason to distinguish values that change from values
that should stay put. In [receipts.chalk](../examples/receipts.chalk),
`row` and `total` change every time the loop runs. The unit price is fixed.
Each row also has a fixed charge, calculated when that row starts.

```sh
python3 -m chalkstep run examples/receipts.chalk --input units=4 --input price=7
python3 -m chalkstep walk examples/receipts.chalk --input units=4 --input price=7 --statements --start 8 --count 5
```

The first command prints 7, 14, 21, 28 and the total 70, one per line.
The second shows the first charge being created, used and cleared.
The next visit to the same declaration calculates 14.

## What can change

```text
let price = 7;
const original = price;
price = 12;
{ let original = original + 1; original = 3; print original; }
print original;
```

The inner initializer reads the outer 7. Its new mutable binding then
holds 8 and later 3. Leaving the block restores visibility of the original
7. The program prints 3 and 7.

* Use `let` when you plan to assign another value to the same binding.
* Use `const` to ask the resolver to reject any assignment to that binding,
  even in an untaken branch. The diagnostic points at the assigned name.
* An initializer can call pure functions, read inputs and fail at run time.
  Each loop entry initializes a new binding. Both `break` and `continue`
  clear the bindings in the scopes they exit.
* The spelling is contextual. Existing code such as `let const=3; const=4;`
  remains valid. The syntax tree marks a declaration with kind `const`.
  The symbol index labels it `constant`.

## At the prompt

```text
let n = 3
const snapshot = n
n = 8
:vars
snapshot = 5
snapshot
```

Type those lines in `python3 -m chalkstep repl`. The variables view lists
`snapshot` as read-only. The attempted write fails before execution, and
the final expression still prints 3. A successful declaration survives
later entries and exports through `:save`. Undoing that entry removes
the protection with its value. Python hosts can read `Console.constants`,
a frozen set of names.

## What the bytecode shows

Mutability is checked during source resolution. Both declarations use the
same store and scope instructions. Handwritten assembly can store to a
slot directly. A variable's spelling in the source map does not impose a
run-time access rule on arbitrary bytecode. [Constant propagation](propagation.md)
can optimize a proven literal in either kind of declaration. It leaves
the store visible to the debugger.
