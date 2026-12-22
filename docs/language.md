# Language reference

## Grammar

```text
program    = { declaration } { statement } EOF
declaration = "input" id ";"
            | "fn" id "(" [ id { "," id } ] ")" "=" expression ";"
statement  = ("let" | "const") id "=" expression ";"
           | id "=" expression ";"
           | "print" expression ";"
           | "assert" expression ";"
           | "if" expression block [ "else" block ]
           | "while" expression block
           | "break" ";" | "continue" ";"
           | block
block      = "{" { statement } "}"
expression = binary [ "?" expression ":" expression ]
binary     = prefix { binary-op prefix }     (precedence below)
prefix     = ("-" | "!") prefix | number | "(" expression ")"
           | id [ "(" [ expression { "," expression } ] ")" ]
number     = [0-9]+
id         = [A-Za-z_][A-Za-z0-9_]{0,63}
```

The six words `let`, `print`, `assert`, `if`, `else` and `while` are reserved. The words `const`, `input`, `fn`, `break` and `continue` have a special meaning at the start of a statement unless followed by an assignment sign. Each can still name a variable. Input and function declarations precede ordinary statements. They may be interleaved. See [binding semantics](inputs.md). Names are case-sensitive. Tokens can be separated by spaces, tabs, LF or CR. A double slash starts a comment through the next LF or end of file. Source offsets count Unicode characters from zero. Lines and columns start at one, LF starts a new line and each tab counts as one character. A diagnostic range includes its start and excludes its end.

## Values and expressions

The only value type is a signed 64-bit integer. Literals are decimal, including those with leading zeros. The literal `-9223372036854775808` is accepted as the minimum value. The positive magnitude is outside the language's range on its own. Operations that overflow fail at the operator. Zero is false. Every other value is true. Comparisons and logical operations produce zero or one.

| Binding strength, strongest first | Operators | Association |
| --- | --- | --- |
| Unary | `-`, `!` | Right |
| Multiplicative | `*`, `/`, `%` | Left |
| Additive | `+`, `-` | Left |
| Relational | `<`, `<=`, `>`, `>=` | Left |
| Equality | `==`, `!=` | Left |
| Logical AND | `&&` | Left |
| Logical OR | `\|\|` | Left |
| Conditional | `? :` | Right |

Operands evaluate from left to right. AND skips the right operand if the left operand is false. OR skips it if the left operand is true. Write `a < b && b < c` to compare three numbers. Chained relational operators associate like arithmetic.

The [conditional expression](conditional.md) `test ? yes : no` evaluates `test` once, then evaluates exactly one arm. It returns the chosen integer unchanged. The true arm runs when `test` is nonzero. Both arms must still pass static checks. A nested expression `a ? b : c ? d : e` groups as `a ? b : (c ? d : e)`.

Division truncates toward zero, so `-7 / 3` is -2 and `-7 % 3` is -1. The remainder has the dividend's sign or is zero. Both operators reject a zero divisor. Dividing the minimum signed integer by -1 overflows. Its remainder with -1 is zero.

## Pure functions

A function defines one expression over named integer parameters. A call evaluates all its arguments once in order, then evaluates that expression with the resulting values. Function names live in a separate namespace. A body can call earlier definitions and cannot capture globals, refer to a later definition or recurse. Definitions are checked even if never called. See [functions and inline code](functions.md) for scope, breakpoints and expansion limits.

## Statements and scopes

Every block introduces a scope. A declaration becomes visible after its initializer and remains visible until its block exits. The initializer can see an outer variable with the same name. Redeclaring a name in its own scope is an error. Assignment updates the nearest visible declaration. With [a constant](constants.md), that update is a static error. A `const` initializer is an ordinary expression evaluated once each time execution reaches its declaration. It may read an input or the current loop variables. All names must resolve even in a skipped expression or dead branch.

The condition of a while loop is evaluated before every iteration. Locals are cleared when each iteration ends. `continue;` reevaluates the nearest enclosing loop's condition. `break;` resumes after that loop. Both clear the local variables belonging to the blocks they leave. Each requires a surrounding loop, even inside a branch that never runs. A statement following an unconditional transfer in the same block is an error. This rule includes nested blocks and `if` statements where both arms transfer. A loop can always fall through for this check, since the compiler does no constant-condition reasoning. Try [stepping through the exits](loops.md).

Top-level bindings remain available in the result. A print appends a single integer to the machine's output. A false assertion raises a runtime error at the assert keyword.

Use [lint](lint.md) for optional warnings about shadowing, unused writes and loops with unchanging conditions.

## Limits and isolation

Both engines default to 100,000 steps. The VM charges each executed opcode including MARK, SITE and HALT. The tree walker charges a visit per simple statement, block entry, loop transfer, control test and evaluated expression node. A skipped conditional arm costs no visits. Their counts are different units. Use the same sufficiently large limit for semantic comparisons. A breakpoint does not consume budget and resuming does not replenish it.

Source has a 65,536-character cap, a nesting limit of 96 for blocks and expanded expressions, a maximum of 256 variable and parameter slots across the whole program and a 64-character limit for each identifier. Bytecode has independent [validation limits](bytecode.md). Embedders choose a positive step budget and can discard a machine at any point.

Chalkstep accepts integers, syntax and bytecode data. It has no foreign-function interface, object access or host callbacks. Python itself runs in the embedding process. For workloads from other users, the host remains responsible for process isolation and resource policy.
